from fastapi import Request
from pydantic import BaseModel, ValidationError


def validate_form(schema: type[BaseModel], values: dict):
    try:
        return schema.model_validate(values), {}
    except ValidationError as exc:
        return None, {str(error["loc"][0]): error["msg"] for error in exc.errors()}


async def form_values(request: Request, *, checkboxes=(), lists=(), nullable=()):
    form = await request.form()
    values = dict(form)
    values.pop("csrf_token", None)
    for name in checkboxes:
        values[name] = form.get(name) in {"1", "on", "true", "y"}
    for name in lists:
        values[name] = form.getlist(name)
    for name in nullable:
        if values.get(name) == "":
            values[name] = None
    return values
