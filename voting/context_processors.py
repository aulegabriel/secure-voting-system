from django.conf import settings


def site(request):
    return {"SITE_NAME": settings.SITE_NAME, "INSTITUTION_NAME": settings.INSTITUTION_NAME}
