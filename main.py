import re
from datetime import datetime, timezone
from typing import Optional, List, Any
from fastapi import FastAPI, Request, status, Query
from fastapi.responses import JSONResponse, Response
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, Field

app = FastAPI(title="Team Task Management API", docs_url="/docs", redoc_url="/redoc")

tasks_db: List[dict] = []


class TaskCreateSchema(BaseModel):
    title: str = Field(min_length=3, max_length=150)
    description: str
    assignee: str = Field(min_length=2)
    priority: int = Field(ge=1, le=5)


class TaskUpdateSchema(TaskCreateSchema):
    status: str


class TaskPublicResponse(BaseModel):
    id: int
    title: str
    description: str
    assignee: str
    priority: int
    status: str
    created_at: str


class BusinessException(Exception):
    def __init__(
        self, status_code: int, user_msg: str, error_code: str, error_msg: str
    ):
        self.status_code = status_code
        self.user_msg = user_msg
        self.error_code = error_code
        self.error_msg = error_msg


def create_envelope(
    status_code: int, message: str, data: Any, error: Optional[str], path: str
) -> dict:
    return {
        "statusCode": status_code,
        "message": message,
        "data": data,
        "error": error,
        "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "path": path,
    }


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    errors = exc.errors()
    error_code = "ERR-VAL-422"
    error_msg = "Gateway validation error: Input json parameters datatype hints mismatch or core required fields missing."
    user_msg = "Lỗi: Dữ liệu đầu vào sai định dạng hoặc thiếu trường bắt buộc!"

    for error in errors:
        if "priority" in error.get("loc", []):
            error_code = "ERR-TASK-02"
            error_msg = "Validation error: Priority field numerical bounds limits constraint violation. Value must be ge=1 and le=5."
            user_msg = "Lỗi: Mức độ ưu tiên công việc không hợp lệ (Phải từ 1 đến 5)!"
            break

    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content=create_envelope(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            user_msg,
            None,
            f"{error_code}: {error_msg}",
            request.url.path,
        ),
    )


@app.exception_handler(BusinessException)
async def business_exception_handler(request: Request, exc: BusinessException):
    return JSONResponse(
        status_code=exc.status_code,
        content=create_envelope(
            exc.status_code,
            exc.user_msg,
            None,
            f"{exc.error_code}: {exc.error_msg}",
            request.url.path,
        ),
    )


@app.get("/tasks/search")
async def search_tasks(
    request: Request,
    keyword: Optional[str] = None,
    task_status: Optional[str] = Query(None, alias="status"),
):
    results = tasks_db
    if keyword:
        pattern = re.compile(keyword, re.IGNORECASE)
        results = [
            t
            for t in results
            if pattern.search(t["title"]) or pattern.search(t["assignee"])
        ]
    if task_status:
        results = [t for t in results if t["status"] == task_status]

    public_results = [
        TaskPublicResponse.model_validate(t).model_dump() for t in results
    ]
    return create_envelope(
        status.HTTP_200_OK,
        "Truy vấn thành công",
        {"total": len(public_results), "tasks": public_results},
        None,
        request.url.path,
    )


@app.post("/tasks", status_code=status.HTTP_201_CREATED)
async def create_task(task: TaskCreateSchema, request: Request):
    if any(t["title"] == task.title for t in tasks_db):
        raise BusinessException(
            status.HTTP_400_BAD_REQUEST,
            "Lỗi: Tiêu đề công việc này đã tồn tại trong nhóm!",
            "ERR-TASK-01",
            "Task conflict: Title field values duplicates an existing record in the temporary database storage.",
        )

    new_id = max([t["id"] for t in tasks_db], default=0) + 1
    new_task = task.model_dump()
    new_task.update(
        {
            "id": new_id,
            "status": "todo",
            "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "internal_notes": "",
        }
    )

    tasks_db.append(new_task)
    public_data = TaskPublicResponse.model_validate(new_task).model_dump()
    return create_envelope(
        status.HTTP_201_CREATED,
        "Tạo mới công việc nhóm thành công!",
        public_data,
        None,
        request.url.path,
    )


@app.get("/tasks/{task_id}")
async def read_task(task_id: int, request: Request):
    task = next((t for t in tasks_db if t["id"] == task_id), None)
    if not task:
        raise BusinessException(
            status.HTTP_404_NOT_FOUND,
            "Lỗi: Không tìm thấy ID công việc yêu cầu trong hệ thống!",
            "ERR-TASK-04",
            "Resource missing error: Target task entity parameter [task_id] can not be located within current active database scope.",
        )
    public_data = TaskPublicResponse.model_validate(task).model_dump()
    return create_envelope(
        status.HTTP_200_OK, "Truy vấn thành công", public_data, None, request.url.path
    )


@app.put("/tasks/{task_id}")
async def update_task(task_id: int, task_update: TaskUpdateSchema, request: Request):
    task_idx = next((i for i, t in enumerate(tasks_db) if t["id"] == task_id), None)
    if task_idx is None:
        raise BusinessException(
            status.HTTP_404_NOT_FOUND,
            "Lỗi: Không tìm thấy ID công việc yêu cầu trong hệ thống!",
            "ERR-TASK-04",
            "Resource missing error: Target task entity parameter [task_id] can not be located within current active database scope.",
        )

    if task_update.status not in ["todo", "in_progress", "done"]:
        raise BusinessException(
            status.HTTP_400_BAD_REQUEST,
            "Lỗi: Trạng thái công việc cập nhật không đúng quy định!",
            "ERR-TASK-03",
            "Business logic error: Invalid task status value. Allowed enumerated selection list: ['todo', 'in_progress', 'done'].",
        )

    updated_data = task_update.model_dump()
    tasks_db[task_idx].update(updated_data)
    public_data = TaskPublicResponse.model_validate(tasks_db[task_idx]).model_dump()
    return create_envelope(
        status.HTTP_200_OK, "Cập nhật thành công", public_data, None, request.url.path
    )


@app.delete("/tasks/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_task(task_id: int):
    task_idx = next((i for i, t in enumerate(tasks_db) if t["id"] == task_id), None)
    if task_idx is None:
        raise BusinessException(
            status.HTTP_404_NOT_FOUND,
            "Lỗi: Không tìm thấy ID công việc yêu cầu trong hệ thống!",
            "ERR-TASK-04",
            "Resource missing error: Target task entity parameter [task_id] can not be located within current active database scope.",
        )

    tasks_db.pop(task_idx)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
