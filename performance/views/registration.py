from pathlib import PurePosixPath

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import F
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views import View
from django.views.generic import CreateView

from performance.files import evidence_file_response
from performance.forms import ActivityDraftForm, ActivityPhotosForm, ActivityReviewForm
from performance.models import Activity, ActivityReview
from performance.registration import (
    AUTHOR_EDITABLE_STATES, PHOTO_FIELDS, active_activity_reviewer, active_registrar,
    approved_activities_for_goal, at_review_revision, record_activity_review, save_registration,
    scoped_review_activities, user_can_review,
)
from performance.scoping import active_employee, is_unrestricted, scope_queryset_for_user


class ActivityDraftCreateView(LoginRequiredMixin, CreateView):
    model = Activity
    form_class = ActivityDraftForm
    template_name = 'performance/activity_registration.html'

    def dispatch(self, request, *args, **kwargs):
        self.author = active_registrar(request.user)
        if self.author is None:
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), 'user': self.request.user}

    def get_context_data(self, **kwargs):
        return super().get_context_data(author=self.author, editable=True, **kwargs)

    def get_success_url(self):
        messages.success(self.request, 'Actividad guardada como borrador.')
        return reverse('performance:activity_registration', kwargs={'code': self.object.code})


def registration_queryset(user, author):
    activities = Activity.objects.exclude(evidence_mode=Activity.EvidenceMode.LEGACY)
    if is_unrestricted(user):
        return activities
    visible = activities.none()
    if author:
        visible = activities.filter(employee=author)
    if user_can_review(user) and user.has_perm('performance.view_validation') and active_employee(user):
        visible |= scope_queryset_for_user(activities, user, 'employee__').exclude(status=Activity.STATUS_DRAFT)
    return visible


class ActivityRegistrationView(LoginRequiredMixin, View):
    template_name = 'performance/activity_registration.html'

    def get(self, request, code):
        author = active_registrar(request.user)
        activity = get_object_or_404(registration_queryset(request.user, author), code=code)
        editable = author is not None and activity.employee_id == author.pk and activity.status in AUTHOR_EDITABLE_STATES
        form = ActivityDraftForm(instance=activity, user=request.user) if editable else None
        return self.render(request, activity, form, ActivityPhotosForm(), editable)

    def post(self, request, code):
        if request.POST.get('action') == 'review':
            return self.post_review(request, code)
        author = active_registrar(request.user)
        if author is None:
            raise PermissionDenied
        owned = Activity.objects.filter(employee=author).exclude(evidence_mode=Activity.EvidenceMode.LEGACY)
        activity = get_object_or_404(owned, code=code)
        if activity.status not in AUTHOR_EDITABLE_STATES:
            messages.info(request, 'La actividad ya fue enviada a revisión.')
            return redirect('performance:activity_registration', code=code)
        correction = activity.status == ActivityReview.Decision.CORRECTION
        photos = ActivityPhotosForm(request.POST, request.FILES)
        valid_photos = photos.is_valid()
        revision = photos.cleaned_data.get('review_revision') or 0
        if 'review_revision' in photos.errors:
            messages.error(request, 'Vuelve a abrir el registro para enviar la revisión vigente.')
            return redirect('performance:activity_registration', code=code)

        with transaction.atomic():
            # Serializa guardados y reenvíos, y rechaza formularios de una ronda anterior.
            if not at_review_revision(owned, revision).filter(pk=activity.pk, status=activity.status).update(status=F('status')):
                messages.info(request, 'La actividad cambió desde que abriste el formulario. Revisa su estado actual.')
                return redirect('performance:activity_registration', code=code)
            activity = owned.get(pk=activity.pk)
            form = ActivityDraftForm(request.POST, instance=activity, user=request.user)
            valid_activity = form.is_valid()
            send = request.POST.get('action') == 'send'
            if valid_activity and valid_photos:
                if correction and not send:
                    form.add_error(None, 'Usa Reenviar a revisión para aplicar los cambios de la corrección.')
                elif correction and not form.has_changed() and not any(photos.cleaned_data[field] for field in PHOTO_FIELDS):
                    form.add_error(None, 'Actualiza los datos o reemplaza una foto antes de reenviar la actividad.')
                if send and form.cleaned_data['evidence_mode'] == Activity.EvidenceMode.REQUIRED_PAIR:
                    saved = set(activity.evidence_items.exclude(file='').values_list('photo_stage', flat=True))
                    for field, stage in PHOTO_FIELDS.items():
                        if not photos.cleaned_data[field] and stage not in saved:
                            photos.add_error(field, 'Adjunta esta foto para enviar la actividad a revisión.')
                if not form.errors and not photos.errors:
                    save_registration(form, photos, send)
                    if correction:
                        messages.success(request, 'Actividad reenviada a revisión.')
                    else:
                        messages.success(request, 'Actividad enviada a revisión.' if send else 'Borrador guardado.')
                    return redirect('performance:activity_registration', code=code)
        return self.render(request, activity, form, photos, True)

    def post_review(self, request, code):
        reviewer = active_activity_reviewer(request.user)
        if reviewer is None:
            raise PermissionDenied
        activities = scoped_review_activities(request.user)
        activity = get_object_or_404(activities, code=code)
        if activity.employee_id == reviewer.pk:
            raise PermissionDenied

        form = ActivityReviewForm(request.POST)
        if activity.status == Activity.STATUS_PENDING and not form.is_valid():
            return self.render(request, activity, None, ActivityPhotosForm(), False, review_form=form)

        review = None
        if activity.status == Activity.STATUS_PENDING:
            review = record_activity_review(activities, activity, reviewer, form)
        if review is None and activity.status == Activity.STATUS_PENDING:
            messages.info(request, 'La entrega cambió desde que abriste la revisión. Comprueba las fotos actuales.')
        elif review is None:
            messages.info(request, 'Esta actividad ya tiene una decisión registrada.')
        else:
            messages.success(request, 'Decisión registrada.')
        return redirect('performance:activity_registration', code=code)

    def render(self, request, activity, form, photos, editable, review_form=None):
        attached = {photo.photo_stage: photo for photo in activity.evidence_items.filter(photo_stage__in=PHOTO_FIELDS.values())}
        reviewer = active_activity_reviewer(request.user)
        reviewer_screen = reviewer is not None and activity.employee_id != reviewer.pk and (
            reviewer.delegation_id == activity.employee.delegation_id or is_unrestricted(request.user)
        )
        history = list(activity.reviews.select_related('reviewer').order_by('-pk'))
        latest_review = history[0] if history else None
        revision = latest_review.pk if latest_review else 0
        photos.initial['review_revision'] = revision
        if reviewer_screen and activity.status == Activity.STATUS_PENDING and review_form is None:
            review_form = ActivityReviewForm(initial={'review_revision': revision})
        return render(request, self.template_name, {
            'activity': activity, 'author': activity.employee, 'form': form, 'editable': editable,
            'correcting': editable and activity.status == ActivityReview.Decision.CORRECTION,
            'photos': photos,
            'photo_slots': [(photos[field], stage, attached.get(stage)) for field, stage in PHOTO_FIELDS.items()],
            'reviewer_screen': reviewer_screen,
            'review_form': review_form,
            'latest_review': latest_review,
            'previous_reviews': history if review_form is not None else history[1:],
            'approved_count': approved_activities_for_goal(activity),
        })


class ActivityPhotoView(LoginRequiredMixin, View):
    def get(self, request, code, stage):
        if stage not in PHOTO_FIELDS.values():
            raise Http404
        activity = get_object_or_404(registration_queryset(request.user, active_registrar(request.user)), code=code)
        photo = get_object_or_404(activity.evidence_items.exclude(file=''), photo_stage=stage)
        filename = f'{activity.code}-{stage}{PurePosixPath(photo.file.name).suffix}'
        return evidence_file_response(request, photo.file, filename=filename)
