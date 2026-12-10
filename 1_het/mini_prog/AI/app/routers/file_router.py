from fastapi import APIRouter, UploadFile, File, Form, HTTPException

from app.models.models import Ids, ServiceResult
from app.services.file_service import FileService
from app.services.hierarchy_service import build_hierarchy
from app.services.ollama_call import call_llm
from app.tools.base import Scope

router = APIRouter(prefix="/api/chat/files", tags=["api", "chat", "files"])


@router.post("/upload")
async def upload(
    user_id: int = Form(...),
    inv_id: int = Form(...),
    project_id: int = Form(...),
    files: list[UploadFile] = File(...),
    paths: list[str]=Form()
):
    file_service=FileService()
    result = await file_service.upload_qdrant_async(
        user_id=user_id,
        files=files,
        inv_id=inv_id, 
        project_id=project_id,
        paths=paths
    )

    if not result.is_success:
        raise HTTPException(status_code=400, detail=result.message)

    return result

@router.post("/hierarchy")
async def rebuild_hierarchy(
    user_id: int = Form(...),
    inv_id: int = Form(...),
    project_id: int = Form(...),
):
    try:
        result = await build_hierarchy(Scope(user_id, inv_id, project_id), call_llm, FileService().embed)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"hierarchy build failed: {type(e).__name__}")
    return ServiceResult.success(result)
