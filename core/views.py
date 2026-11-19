
from django.shortcuts import render
from django.views.decorators.http import require_GET


# ==========================================================
# HOME
# ==========================================================


def home(request):
    return render(
        request,
        "core/home.html",
    )


# ==========================================================
# ABOUT US
# ==========================================================


def about(request):
    return render(
        request,
        "core/about.html",
    )


# ==========================================================
# TERMS OF SERVICE
# ==========================================================


@require_GET
def terms(request):
    return render(
        request,
        "core/terms.html",
    )


# ==========================================================
# PRIVACY POLICY
# ==========================================================


@require_GET
def privacy(request):
    return render(
        request,
        "core/privacy.html",
    )


# ==========================================================
# COMMUNITY GUIDELINES
# ==========================================================


@require_GET
def community_guidelines(request):
    return render(
        request,
        "core/community_guidelines.html",
    )
