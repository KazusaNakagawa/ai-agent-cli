"""GET / PUT / DELETE /api/investment-policy — the owner's decision rules (#702).

The policy stays in its own file (see ``src.investment_policy`` for why it is
not merged into ``briefing.json``). The body is validated with the same
``InvestmentPolicy`` model ``load_policy()`` uses, so anything saved here loads
on the next briefing / ``bin/portfolio.sh`` run; an invalid body is rejected
with FastAPI's field-level 422 before the file is touched.

``_comment`` keys in a hand-edited file are documentation only: GET drops them
and a save from the UI does not write them back.
"""
import json

from fastapi import APIRouter, Depends, HTTPException

from src import investment_policy as ip
from src.private_files import write_private_text
from web.auth import require_bearer

router = APIRouter(dependencies=[Depends(require_bearer)])


@router.get("/investment-policy", response_model=ip.InvestmentPolicy)
def get_investment_policy() -> ip.InvestmentPolicy:
    try:
        policy = ip.load_policy()
    except ip.InvestmentPolicyError as e:
        # 409: the file exists but conflicts with the schema; saving replaces it.
        raise HTTPException(status_code=409, detail=str(e)) from e
    return policy if policy is not None else ip.InvestmentPolicy()


@router.put("/investment-policy", response_model=ip.InvestmentPolicy)
def put_investment_policy(payload: ip.InvestmentPolicy) -> ip.InvestmentPolicy:
    data = payload.model_dump(mode="json", exclude_none=True)
    write_private_text(ip.policy_path(), json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    return payload


@router.delete("/investment-policy")
def delete_investment_policy() -> dict:
    """Remove the file so every consumer returns to its no-policy behavior."""
    path = ip.policy_path()
    try:
        path.unlink()
    except FileNotFoundError:
        return {"deleted": False}
    return {"deleted": True}
