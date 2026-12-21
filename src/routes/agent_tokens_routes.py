# src/routes/agent_tokens_routes.py
"""
ניהול טוקנים לסוכנים חיצוניים (T37). תחת /api, עם הטוקן הראשי (API_TOKEN), כמו שאר הדשבורד.
הטוקן הגלוי מוחזר רק בתשובה ליצירה. אחר כך נשמר רק ה-hash שלו, ואי אפשר לשחזר אותו.
"""
from fastapi import APIRouter, HTTPException, Path

from db.jobs_repository import create_agent_token, list_agent_tokens, revoke_agent_token
from models.job_models import INT32_MAX, AgentTokenCreate
from services.auth import new_agent_token

router = APIRouter(tags=["agent-tokens"])


@router.post("/agent-tokens")
async def create_token(req: AgentTokenCreate):
    """
    יוצר טוקן לסוכן ומחזיר אותו גלוי, פעם אחת בלבד:
    {id, name, token, token_prefix, scopes, created_at}.
    """
    token, token_hash, prefix = new_agent_token()
    row = await create_agent_token(req.name, token_hash, prefix)
    return {**row, "token": token}


@router.get("/agent-tokens")
async def get_tokens():
    """כל הטוקנים, בלי הטוקן ובלי ה-hash: id, name, token_prefix, scopes, created_at, last_used_at, revoked_at."""
    return await list_agent_tokens()


@router.delete("/agent-tokens/{token_id}")
async def revoke_token(token_id: int = Path(..., ge=1, le=INT32_MAX)):
    """ביטול טוקן (רך: revoked_at). מהרגע הזה הסוכן מקבל 401. טוקן שלא קיים -> 404."""
    if not await revoke_agent_token(token_id):
        raise HTTPException(status_code=404, detail="Agent token not found")
    return {"message": "Agent token revoked"}
