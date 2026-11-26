from django import forms

from .models import CommunityPost, PostComment


class CommunityPostForm(forms.ModelForm):
    class Meta:
        model = CommunityPost
        fields = ["content"]
        widgets = {
            "content": forms.Textarea(
                attrs={
                    "rows": 5,
                    "maxlength": 5000,
                    "placeholder": (
                        "Share what you're building, learning, "
                        "or exploring..."
                    ),
                    "class": (
                        "w-full resize-y rounded-2xl border "
                        "border-white/10 bg-[#0B1220] px-4 py-4 "
                        "text-sm leading-7 text-slate-100 "
                        "placeholder:text-slate-500 "
                        "focus:border-cyan-400/50 focus:outline-none "
                        "focus:ring-2 focus:ring-cyan-400/20"
                    ),
                }
            ),
        }

    def clean_content(self):
        content = (self.cleaned_data.get("content") or "").strip()

        if not content:
            raise forms.ValidationError("Please write something before posting.")

        if len(content) > 5000:
            raise forms.ValidationError(
                "Your post cannot exceed 5,000 characters."
            )

        return content


class PostCommentForm(forms.ModelForm):
    class Meta:
        model = PostComment
        fields = ["content"]
        widgets = {
            "content": forms.Textarea(
                attrs={
                    "rows": 3,
                    "maxlength": 2000,
                    "placeholder": "Write a thoughtful comment...",
                    "class": (
                        "w-full resize-y rounded-2xl border "
                        "border-white/10 bg-[#0B1220] px-4 py-3 "
                        "text-sm leading-7 text-slate-100 "
                        "placeholder:text-slate-500 "
                        "focus:border-cyan-400/50 focus:outline-none "
                        "focus:ring-2 focus:ring-cyan-400/20"
                    ),
                }
            ),
        }

    def clean_content(self):
        content = (self.cleaned_data.get("content") or "").strip()

        if not content:
            raise forms.ValidationError("Please write a comment.")

        if len(content) > 2000:
            raise forms.ValidationError(
                "Your comment cannot exceed 2,000 characters."
            )

        return content


class CommunityPostCreationForm(forms.Form):
    """Creation input; final validation belongs to the service."""

    content = forms.CharField(
        required=False,
        max_length=5000,
        strip=True,
        widget=CommunityPostForm._meta.widgets["content"],
    )

    def __init__(self, *args, uploads=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.uploads = tuple(uploads)

    def clean(self):
        cleaned = super().clean()

        from media_security.policy import MAX_COMMUNITY_PHOTOS

        if len(self.uploads) > MAX_COMMUNITY_PHOTOS:
            raise forms.ValidationError(
                "A post cannot contain more than four photographs."
            )

        if (
            "content" not in self.errors
            and not cleaned.get("content")
            and not self.uploads
        ):
            self.add_error(
                "content",
                "A post must contain text or photographs.",
            )

        return cleaned
