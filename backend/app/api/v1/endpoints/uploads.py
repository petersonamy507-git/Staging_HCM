"""Excel uploads: sample templates and reading a workbook (or CSV) into a table for the screen that asked."""

from __future__ import annotations

from fastapi.concurrency import run_in_threadpool
from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile, status

from app.api.deps import current_user
from app.models import User
from app.services import upload_templates as templates

router = APIRouter(prefix="/uploads", tags=["uploads"])

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _problem(error: templates.UploadError) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(error))


@router.get("/templates")
def list_templates(_: User = Depends(current_user)) -> list[dict[str, object]]:
    return [{"key": key, "title": spec["title"], "file": f"{spec['file']}.xlsx", "columns": spec["columns"], "options": spec["options"]}
            for key, spec in templates.registry().items() if not key.startswith("_")]


@router.get("/templates/{key}")
def download_template(key: str, from_date: str = Query("", max_length=12), to_date: str = Query("", max_length=12), fields: str = Query("", max_length=3000), _: User = Depends(current_user)) -> Response:
    """The sample workbook of one upload screen. The register-style ones (attendance register, amend shift, unscheduled
    employees) take a From and To date and get one column per day. ``fields`` is a comma separated list of the columns an Employee Specific sample keeps."""
    from app.services.leave import parse_day

    try:
        if key in templates.registry().get("_grids", {}):
            start, end = parse_day(from_date), parse_day(to_date)
            if not start or not end:
                if key != "unschedule-employee":
                    raise templates.UploadError("From Date and To Date are required.")
                start = end = parse_day("2000-01-01")  # unused for this layout
            content, filename = templates.build_grid(key, start, end)
        else:
            content, filename = templates.build_template(key, [name.strip() for name in fields.split(",") if name.strip()])
    except templates.UploadError as error:
        raise _problem(error) from None
    return Response(content, media_type=XLSX, headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.post("/parse")
async def parse_upload(file: UploadFile = File(...), _: User = Depends(current_user)) -> dict[str, object]:
    """Reads the first sheet of an .xlsx (or a .csv) into rows of text, header row first. Nothing is stored."""
    content = await file.read(templates.MAX_BYTES + 1)
    try:
        table = await run_in_threadpool(templates.read_table, file.filename or "", content)  # parsing never holds up the other requests
    except templates.UploadError as error:
        raise _problem(error) from None
    return {"rows": table, "count": len(table) - 1}
