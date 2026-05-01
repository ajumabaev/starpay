from django.http import JsonResponse

def handler404(request, exception=None):
    return JsonResponse({
        "error": True,
        "status": 404,
        "message": "Endpoint not found"
    }, status=404)

def handler500(request):
    return JsonResponse({
        "error": True,
        "status": 500,
        "message": "Internal server error"
    }, status=500)