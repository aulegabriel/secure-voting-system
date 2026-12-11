import csv
import io

from django import forms
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError

from .models import Candidate, Election, Position, User


class BootstrapMixin:
    def _bootstrap(self):
        for name, field in self.fields.items():
            w = field.widget
            if isinstance(w, forms.CheckboxInput):
                w.attrs.setdefault("class", "form-check-input")
            elif isinstance(w, forms.Select):
                w.attrs.setdefault("class", "form-select")
            else:
                w.attrs.setdefault("class", "form-control")


# ------------------------------------------------------------------ Authentication

class LoginForm(BootstrapMixin, forms.Form):
    voter_code = forms.CharField(label="Voter ID (Matric No / Staff ID)", max_length=30,
                                 widget=forms.TextInput(attrs={"autofocus": True, "autocomplete": "username",
                                                               "placeholder": "e.g. BUS/CMP/23/54226"}))
    password = forms.CharField(widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}))

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self._bootstrap()


class OTPForm(BootstrapMixin, forms.Form):
    otp = forms.CharField(label="6-digit code", min_length=6, max_length=6,
                          widget=forms.TextInput(attrs={"inputmode": "numeric", "autocomplete": "one-time-code",
                                                        "pattern": "[0-9]{6}", "autofocus": True,
                                                        "class": "form-control otp-input", "placeholder": "••••••"}))

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self._bootstrap()

    def clean_otp(self):
        code = self.cleaned_data["otp"].strip()
        if not code.isdigit():
            raise ValidationError("The code contains only digits.")
        return code


# ------------------------------------------------------------------ Admin: elections

class DateTimeLocal(forms.DateTimeInput):
    input_type = "datetime-local"

    def __init__(self, **kw):
        super().__init__(format="%Y-%m-%dT%H:%M", **kw)


class ElectionForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = Election
        fields = ["title", "description", "start_time", "end_time", "results_public"]
        widgets = {
            "start_time": DateTimeLocal(),
            "end_time": DateTimeLocal(),
            "description": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        for f in ("start_time", "end_time"):
            self.fields[f].input_formats = ["%Y-%m-%dT%H:%M"]
        self._bootstrap()

    def clean(self):
        data = super().clean()
        s, e = data.get("start_time"), data.get("end_time")
        if s and e and e <= s:
            raise ValidationError("End time must be after the start time.")
        return data


class PositionForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = Position
        fields = ["position_title", "order"]
        labels = {"position_title": "Position title"}

    def __init__(self, *a, election=None, **kw):
        self.election = election
        super().__init__(*a, **kw)
        self._bootstrap()

    def clean_position_title(self):
        title = self.cleaned_data["position_title"].strip()
        qs = Position.objects.filter(election=self.election, position_title__iexact=title)
        if self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise ValidationError("This position already exists in the election.")
        return title


class CandidateForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = Candidate
        fields = ["position", "full_name", "manifesto", "photo"]
        widgets = {"manifesto": forms.Textarea(attrs={"rows": 4})}

    def __init__(self, *a, election=None, **kw):
        super().__init__(*a, **kw)
        self.fields["position"].queryset = Position.objects.filter(election=election)
        self.fields["photo"].help_text = "JPG or PNG, max 2 MB"
        self._bootstrap()

    def clean_photo(self):
        photo = self.cleaned_data.get("photo")
        if photo and hasattr(photo, "size") and photo.size > 2 * 1024 * 1024:
            raise ValidationError("Photo must be 2 MB or smaller.")
        return photo


# ------------------------------------------------------------------ Admin: voters

class VoterForm(BootstrapMixin, forms.ModelForm):
    password = forms.CharField(
        required=False, widget=forms.PasswordInput(render_value=False),
        help_text="Required for new voters. Leave blank when editing to keep the current password.",
    )

    class Meta:
        model = User
        fields = ["voter_code", "full_name", "email", "is_active"]
        labels = {"is_active": "Accredited (allowed to log in and vote)"}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self._bootstrap()

    def clean_voter_code(self):
        return self.cleaned_data["voter_code"].strip().upper()

    def clean_email(self):
        return self.cleaned_data["email"].strip().lower()

    def clean_password(self):
        pw = self.cleaned_data.get("password")
        if not self.instance.pk and not pw:
            raise ValidationError("Set an initial password for the voter.")
        if pw:
            validate_password(pw, self.instance)
        return pw

    def save(self, commit=True):
        user = super().save(commit=False)
        user.role = User.Role.VOTER
        if self.cleaned_data.get("password"):
            user.set_password(self.cleaned_data["password"])
        if commit:
            user.save()
        return user


class VoterImportForm(forms.Form):
    file = forms.FileField(
        label="CSV file",
        help_text="Columns: voter_code, full_name, email, password (header row required).",
        widget=forms.ClearableFileInput(attrs={"class": "form-control", "accept": ".csv"}),
    )

    REQUIRED = {"voter_code", "full_name", "email", "password"}

    def clean_file(self):
        f = self.cleaned_data["file"]
        if f.size > 1024 * 1024:
            raise ValidationError("CSV must be 1 MB or smaller.")
        try:
            text = f.read().decode("utf-8-sig")
        except UnicodeDecodeError:
            raise ValidationError("Save the CSV as UTF-8 and try again.")
        reader = csv.DictReader(io.StringIO(text))
        headers = {h.strip().lower() for h in (reader.fieldnames or [])}
        if not self.REQUIRED.issubset(headers):
            raise ValidationError(f"Missing columns: {', '.join(sorted(self.REQUIRED - headers))}")
        rows = [{k.strip().lower(): (v or "").strip() for k, v in r.items() if k} for r in reader]
        if not rows:
            raise ValidationError("The CSV has no voter rows.")
        return rows
