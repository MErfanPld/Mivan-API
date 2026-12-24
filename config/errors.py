from rest_framework.views import exception_handler as default_exception_handler
from rest_framework.response import Response
from django.db import IntegrityError
from django.core.exceptions import ValidationError as DjangoValidationError
from django.http import JsonResponse
from django.views import defaults


def _messages(value):
    if isinstance(value,dict):
        result=[]
        for key,item in value.items():
            result.extend(f"{key}: {message}" for message in _messages(item))
        return result
    if isinstance(value,(list,tuple)):
        return [message for item in value for message in _messages(item)]
    return [str(value)]


def exception_handler(exc,context):
    if isinstance(exc,IntegrityError):
        return Response({"detail":"Conflict with existing data."},status=409)
    if isinstance(exc,DjangoValidationError):
        details=getattr(exc,"message_dict",None) or {"non_field_errors":exc.messages}
        return Response({"detail":"Invalid data.","fields":{k:_messages(v) for k,v in details.items()}},status=400)
    response=default_exception_handler(exc,context)
    if response is None:
        return None
    if not isinstance(response.data,dict):
        response.data={"detail":"Request rejected.","fields":{"non_field_errors":_messages(response.data)}}
    elif "detail" not in response.data:
        source=dict(response.data)
        # Preserve field keys for the existing editor while also honoring the
        # shared Error contract's detail + fields projection.
        response.data={**source,"detail":"Invalid data.","fields":{k:_messages(v) for k,v in source.items()}}
    return response


def _api_error(request,status,detail):
    response=JsonResponse({"detail":detail},status=status)
    response["Cache-Control"]="no-store"
    response["X-Robots-Tag"]="noindex, nofollow"
    return response

def bad_request(request,exception):
    return _api_error(request,400,"Bad request.") if request.path.startswith("/api/") else defaults.bad_request(request,exception)
def forbidden(request,exception):
    return _api_error(request,403,"Forbidden.") if request.path.startswith("/api/") else defaults.permission_denied(request,exception)
def not_found(request,exception):
    return _api_error(request,404,"Not found.") if request.path.startswith("/api/") else defaults.page_not_found(request,exception)
def server_error(request):
    return _api_error(request,500,"Server error.") if request.path.startswith("/api/") else defaults.server_error(request)
