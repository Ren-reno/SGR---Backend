from pathlib import Path
from uuid import uuid4

from django.db import transaction
from django.db.models import BigIntegerField, OuterRef, Subquery, Value
from django.db.models.functions import Coalesce
from django.utils import timezone

from performance.models import Activity, ActivityReview, Evidence
from performance.scoping import active_employee, is_unrestricted, scope_queryset_for_user


PHOTO_FOLDER = 'activity-photos/'
PHOTO_FIELDS = {
    'before': Evidence.PhotoStage.BEFORE,
    'after': Evidence.PhotoStage.AFTER,
}
REVIEWER_GROUPS = ('Administrador', 'Verificador')
AUTHOR_EDITABLE_STATES = (Activity.STATUS_DRAFT, ActivityReview.Decision.CORRECTION)


def user_can_review(user):
    return user.is_authenticated and (
        user.is_superuser or user.groups.filter(name__in=REVIEWER_GROUPS).exists()
    )


def active_activity_reviewer(user):
    if not user.has_perms(('performance.view_validation', 'performance.add_validation')) or not user_can_review(user):
        return None
    return active_employee(user)


def scoped_review_activities(user):
    submitted = Activity.objects.exclude(
        evidence_mode=Activity.EvidenceMode.LEGACY,
    ).exclude(status=Activity.STATUS_DRAFT)
    return scope_queryset_for_user(submitted, user, 'employee__')


def is_registrar(user):
    return (
        user.is_authenticated
        and user.groups.filter(name='Funcionario').exists()
        and not is_unrestricted(user)
    )


def active_registrar(user):
    if not is_registrar(user):
        return None
    return active_employee(user)


def hide_activity_drafts(queryset, activity_prefix=''):
    return queryset.exclude(**{
        f'{activity_prefix}status': Activity.STATUS_DRAFT,
        f'{activity_prefix}evidence_mode__in': [Activity.EvidenceMode.REQUIRED_PAIR, Activity.EvidenceMode.OPTIONAL],
    })


def scope_operational_records(queryset, user, activity_prefix=''):
    if is_registrar(user):
        return queryset.filter(**{f'{activity_prefix}employee__user': user})
    if is_unrestricted(user):
        return queryset
    if user.has_perm('performance.view_validation'):
        return hide_activity_drafts(queryset, activity_prefix)
    return queryset.filter(**{f'{activity_prefix}evidence_mode': Activity.EvidenceMode.LEGACY})


def save_registration(form, photos, send):
    """Guarda los cambios dentro de la transacción que bloquea la actividad."""
    activity = form.save(commit=False)
    activity.status = Activity.STATUS_PENDING if send else Activity.STATUS_DRAFT
    photo_storage = Evidence._meta.get_field('file').storage
    uploaded_names = []
    replaced_names = []
    try:
        activity.save()
        for field, stage in PHOTO_FIELDS.items():
            upload = photos.cleaned_data.get(field)
            if upload is None:
                continue
            evidence = activity.evidence_items.filter(photo_stage=stage).first()
            if evidence is None:
                evidence = Evidence(activity=activity, photo_stage=stage)
            elif evidence.file.name.startswith(PHOTO_FOLDER):
                replaced_names.append(evidence.file.name)
            filename = f'{PHOTO_FOLDER}{uuid4().hex}{Path(upload.name).suffix.lower()}'
            stored_name = photo_storage.save(filename, upload)
            uploaded_names.append(stored_name)
            evidence.file = stored_name
            evidence.date = timezone.localdate()
            evidence.save()
        if send:
            activity.evidence_items.update(review_status=Evidence.REVIEW_STATUS_PENDIENTE)
    except Exception:
        for name in uploaded_names:
            photo_storage.delete(name)
        raise

    def remove_replaced_photos():
        for name in replaced_names:
            photo_storage.delete(name)

    transaction.on_commit(remove_replaced_photos, robust=True)
    return activity


def at_review_revision(activities, revision):
    latest_review = ActivityReview.objects.filter(activity_id=OuterRef('pk')).order_by('-pk')
    return activities.alias(
        active_revision=Coalesce(
            Subquery(latest_review.values('pk')[:1]), Value(0), output_field=BigIntegerField(),
        ),
    ).filter(active_revision=revision)


def record_activity_review(activities, activity, reviewer, form):
    with transaction.atomic():
        decision = form.cleaned_data['decision']
        revision = form.cleaned_data['review_revision'] or 0
        # Reclamar la transición para esta entrega, incluso si la actividad ya
        # volvió a Pendiente por una corrección posterior.
        changed = at_review_revision(activities, revision).filter(
            pk=activity.pk, status=Activity.STATUS_PENDING,
        ).exclude(employee=reviewer).update(status=decision)
        if not changed:
            return None
        review = form.save(commit=False)
        review.activity = activity
        review.reviewer = reviewer
        review.save()
        activity.evidence_items.update(review_status=decision)
        return review


def approved_activities_for_goal(activity):
    if not activity.meta_id or activity.meta.period_id != activity.period_id:
        return None
    # El avance se calcula desde las actividades, no desde las fotos o las
    # solicitudes HTTP. Cada actividad aprobada aporta una sola unidad.
    return Activity.objects.filter(
        employee_id=activity.employee_id, meta_id=activity.meta_id, period_id=activity.period_id,
        status=ActivityReview.Decision.APPROVED, reviews__decision=ActivityReview.Decision.APPROVED,
    ).exclude(evidence_mode=Activity.EvidenceMode.LEGACY).values('pk').distinct().count()
