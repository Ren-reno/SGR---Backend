from datetime import timedelta
from io import BytesIO, StringIO
from urllib.parse import urlencode
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from organization.models import Delegation, Employee, Position
from performance.management.commands.seed_sgr import Command
from performance.models import Activity, ActivityReview, Evidence, Meta, Period
from performance.tests import MediaRootMixin, make_activity, make_world


def photo(name, color='blue'):
    content = BytesIO()
    Image.new('RGB', (8, 8), color=color).save(content, format='PNG')
    return SimpleUploadedFile(name, content.getvalue(), content_type='image/png')


class ActivityRegistrationTests(MediaRootMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.centro, cls.employee, cls.period, cls.attention = make_world()
        cls.today = timezone.localdate()
        cls.period.start_date = cls.today.replace(month=1, day=1)
        cls.period.end_date = cls.today.replace(month=12, day=31)
        cls.period.save()
        cls.groups = Command(stdout=StringIO())._crear_grupos()
        cls.employee.user.groups.add(cls.groups['Funcionario'])
        cls.other_employee = cls.make_member('colega', cls.centro, 'Funcionario')
        norte = Delegation.objects.create(id='D-N', name='Norte', scope='x')
        cls.verifier = cls.make_member('ver-centro', cls.centro, 'Verificador')
        cls.north_verifier = cls.make_member('ver-norte', norte, 'Verificador')

    @classmethod
    def make_member(cls, username, delegation, role):
        user = get_user_model().objects.create_user(username)
        user.groups.add(Group.objects.get(name=role))
        return Employee.objects.create(
            institutional_id=username, user=user, delegation=delegation,
            position=cls.employee.position, name=username,
        )

    def setUp(self):
        self.client.force_login(self.employee.user)

    def payload(self, **updates):
        return {
            'period': self.period.pk, 'activity_type': 'Limpieza', 'service': 'Terreno',
            'attention': self.attention.pk, 'sub_attention': 'Plaza', 'date': self.today.isoformat(),
            'request_description': 'Retirar residuos', 'action_taken': 'Limpieza de plaza',
            'evidence_mode': Activity.EvidenceMode.REQUIRED_PAIR,
            **updates,
        }

    def create_draft(self, **updates):
        data = self.payload(**updates)
        response = self.client.post(reverse('performance:activity_create'), data)
        self.assertEqual(response.status_code, 302)
        activity = Activity.objects.get(employee=self.employee, request_description=data['request_description'])
        return activity, reverse('performance:activity_registration', args=[activity.code])

    def submit_optional(self, description):
        fields = {'request_description': description, 'evidence_mode': Activity.EvidenceMode.OPTIONAL}
        activity, url = self.create_draft(**fields)
        self.assertRedirects(self.client.post(url, self.payload(action='send', **fields)), url)
        return activity, url

    def verifier_client(self):
        client = Client()
        client.force_login(self.verifier.user)
        return client

    def test_registrar_creates_own_draft_and_can_reopen_it_by_code(self):
        activity, url = self.create_draft(employee=self.other_employee.pk, status='aprobada')
        self.assertEqual(activity.status, Activity.STATUS_DRAFT)
        self.assertContains(self.client.get(url), activity.code)
        self.assertContains(self.client.get(reverse('performance:activity_list')), 'Continuar borrador')
        self.assertEqual(self.client.get(reverse('performance:activity_update', args=[activity.pk])).status_code, 404)

        colleague = Client()
        colleague.force_login(self.other_employee.user)
        self.assertEqual(colleague.get(url).status_code, 404)
        self.assertEqual(colleague.post(url, self.payload(action='send')).status_code, 404)

    def test_operational_activity_requires_both_photos_and_visibly_enters_the_queue(self):
        activity, url = self.create_draft()
        center = Client()
        center.force_login(self.verifier.user)
        north = Client()
        north.force_login(self.north_verifier.user)
        queue = reverse('performance:validation_list') + '?' + urlencode({'activity_code': activity.code})
        self.assertNotContains(center.get(queue), f'href="{url}"')
        self.assertEqual(center.get(url).status_code, 404)

        response = self.client.post(url, self.payload(action='save', before=photo('antes.png')))
        self.assertEqual(response.status_code, 302)
        before = activity.evidence_items.get(photo_stage=Evidence.PhotoStage.BEFORE)
        photo_url = reverse('performance:activity_photo', args=[activity.code, Evidence.PhotoStage.BEFORE])
        preview = self.client.get(photo_url)
        self.assertEqual(preview.headers['Content-Type'], 'image/png')
        preview.close()
        self.assertEqual(center.get(photo_url).status_code, 404)
        self.assertEqual(self.client.get(before.file.url).status_code, 404)

        missing = self.client.post(url, self.payload(action='send'))
        self.assertContains(missing, 'Adjunta esta foto para enviar la actividad a revisión.')
        activity.refresh_from_db()
        self.assertEqual(activity.status, Activity.STATUS_DRAFT)
        self.assertEqual(activity.evidence_items.count(), 1)

        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(url, self.payload(
                action='send', before=photo('reemplazo.png', 'red'), after=photo('despues.png', 'green'),
            ))
        self.assertRedirects(response, url)
        activity.refresh_from_db()
        self.assertEqual(activity.status, Activity.STATUS_PENDING)
        self.assertCountEqual(activity.evidence_items.values_list('photo_stage', flat=True), ['antes', 'despues'])
        self.assertNotEqual(activity.evidence_items.get(pk=before.pk).file.name, before.file.name)
        self.assertFalse(before.file.storage.exists(before.file.name))
        self.assertContains(center.get(queue), f'href="{url}"')
        self.assertNotContains(north.get(queue), f'href="{url}"')
        self.assertEqual(north.get(photo_url).status_code, 404)
        preview = center.get(photo_url)
        self.assertEqual(preview.status_code, 200)
        self.assertEqual(preview.headers['Cache-Control'], 'private, no-store')
        self.assertEqual(preview.headers['X-Content-Type-Options'], 'nosniff')
        expected_bytes = b''.join(preview.streaming_content)
        preview.close()
        for viewer in (center, self.client):
            download = viewer.get(photo_url, {'download': '1'})
            self.assertEqual(download.headers['Content-Disposition'], f'attachment; filename="{activity.code}-antes.png"')
            self.assertEqual(b''.join(download.streaming_content), expected_bytes)
            download.close()
        self.assertRedirects(
            Client().get(photo_url, {'download': '1'}),
            reverse('accounts:login') + f'?next={photo_url}%3Fdownload%3D1',
            fetch_redirect_response=False,
        )
        self.assertEqual(north.get(photo_url, {'download': '1'}).status_code, 404)
        self.verifier.is_active = False
        self.verifier.save(update_fields=['is_active'])
        self.assertEqual(center.get(photo_url, {'download': '1'}).status_code, 404)
        self.assertEqual(center.post(url, self.payload(action='send')).status_code, 403)

        self.assertRedirects(self.client.post(url, self.payload(action='send', before=photo('retry.png'))), url)
        self.assertEqual(activity.evidence_items.count(), 2)

    def test_existing_evidence_links_require_an_active_author_or_scoped_reader(self):
        activity = make_activity(self.employee, self.period, self.attention)
        evidence = Evidence.objects.create(activity=activity, file=photo('antigua.png'), date=self.today)
        url = evidence.file.url
        north = Client()
        north.force_login(self.north_verifier.user)
        colleague = Client()
        colleague.force_login(self.other_employee.user)
        self.assertEqual(Client().get(url).status_code, 401)
        self.assertEqual(north.get(url).status_code, 404)
        self.assertEqual(colleague.get(url).status_code, 404)
        for viewer in (self.client, self.verifier_client()):
            response = viewer.get(url, {'download': '1'})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers['Cache-Control'], 'private, no-store')
            self.assertTrue(response.headers['Content-Disposition'].startswith('attachment;'))
            response.close()
        evidence.soft_delete()
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_optional_photos_allow_submission_but_invalid_uploads_are_rejected(self):
        activity, url = self.create_draft(evidence_mode=Activity.EvidenceMode.OPTIONAL)
        pdf = SimpleUploadedFile('archivo.pdf', b'%PDF-1.4', content_type='application/pdf')
        rejected = self.client.post(url, self.payload(action='save', before=pdf))
        self.assertContains(rejected, 'Seleccione una fotografía JPG, PNG o WebP.')
        self.assertFalse(activity.evidence_items.exists())
        self.assertRedirects(self.client.post(url, self.payload(action='send', evidence_mode=Activity.EvidenceMode.OPTIONAL)), url)
        activity.refresh_from_db()
        self.assertEqual(activity.status, Activity.STATUS_PENDING)

    def test_correction_updates_both_views_and_both_photos_once(self):
        activity, url = self.create_draft()
        self.assertRedirects(self.client.post(url, self.payload(
            action='send', before=photo('antes.png'), after=photo('despues.png'),
        )), url)
        verifier = self.verifier_client()
        decision = ActivityReview.Decision.CORRECTION
        invalid = verifier.post(url, {'action': 'review', 'decision': decision, 'notes': '   '})
        self.assertContains(invalid, 'Escribe una observación')
        activity.refresh_from_db()
        self.assertEqual(activity.status, Activity.STATUS_PENDING)
        self.assertFalse(activity.reviews.exists())

        notes = 'Falta detalle en la fotografía posterior.'
        data = {'action': 'review', 'decision': decision, 'notes': notes}
        self.assertRedirects(verifier.post(url, data), url)
        activity.refresh_from_db()
        self.assertEqual(activity.status, decision)
        self.assertEqual(set(activity.evidence_items.values_list('review_status', flat=True)), {decision})
        review = activity.reviews.get()
        self.assertEqual(review.reviewer_id, self.verifier.pk)
        self.assertEqual(review.notes, notes)
        for viewer in (verifier, self.client):
            response = viewer.get(url)
            self.assertContains(response, 'Corrección solicitada')
            self.assertContains(response, notes)
            self.assertNotContains(response, 'Solicitar corrección')
        queue = reverse('performance:validation_list')
        self.assertContains(
            verifier.get(url), f'<a href="{queue}" aria-current="location">Verificación</a>', html=True,
        )
        self.assertNotContains(verifier.get(queue, {'activity_code': activity.code}), f'href="{url}"')
        query = {'activity_code': activity.code.lower(), 'activity_status': decision}
        self.assertContains(verifier.get(queue, query), f'href="{url}"')
        self.assertRedirects(verifier.post(url, {**data, 'decision': ActivityReview.Decision.APPROVED}), url)
        self.assertEqual(activity.reviews.count(), 1)
        activity.refresh_from_db()
        self.assertEqual(activity.status, decision)

    def test_approval_without_notes_and_rejection_with_notes_allow_optional_photos(self):
        verifier = self.verifier_client()
        for decision, notes in ((ActivityReview.Decision.APPROVED, ''),
                                (ActivityReview.Decision.REJECTED, 'Faltan antecedentes.')):
            with self.subTest(decision=decision):
                activity, url = self.submit_optional(f'Revisión {decision}')
                response = verifier.post(url, {'action': 'review', 'decision': decision, 'notes': notes})
                self.assertRedirects(response, url)
                activity.refresh_from_db()
                self.assertEqual(activity.status, decision)
                self.assertEqual(activity.reviews.get().notes, notes)

    def test_author_and_foreign_delegation_cannot_decide(self):
        activity, url = self.submit_optional('Revisión según delegación')
        data = {'action': 'review', 'decision': ActivityReview.Decision.APPROVED}
        self.assertEqual(self.client.post(url, data).status_code, 403)
        self.employee.user.groups.add(self.groups['Verificador'])
        self.assertEqual(self.client.post(url, data).status_code, 403)
        north = Client()
        north.force_login(self.north_verifier.user)
        self.assertEqual(north.post(url, data).status_code, 404)
        self.assertFalse(activity.reviews.exists())

    def test_review_write_failure_rolls_back_the_status(self):
        activity, url = self.submit_optional('Revisión atómica')
        verifier = self.verifier_client()
        with patch.object(ActivityReview, 'save', side_effect=RuntimeError('fallo de guardado simulado')):
            with self.assertRaises(RuntimeError):
                verifier.post(url, {'action': 'review', 'decision': ActivityReview.Decision.APPROVED})
        activity.refresh_from_db()
        self.assertEqual(activity.status, Activity.STATUS_PENDING)
        self.assertFalse(activity.reviews.exists())

    def make_goal(self, *, position=None, period=None):
        return Meta.objects.create(
            position=position or self.employee.position, period=period or self.period,
            item_name='Limpieza de plazas', target_value=5, unit='actividades', weight=50,
        )

    def test_resend_keeps_code_and_history_and_approval_counts_one_activity(self):
        meta = self.make_goal()
        activity, url = self.create_draft(meta=meta.pk)
        original_code = activity.code
        self.assertRedirects(self.client.post(url, self.payload(
            action='send', meta=meta.pk, before=photo('antes.png'), after=photo('despues.png'),
        )), url)
        verifier = self.verifier_client()
        notes = 'Mejora la foto posterior.'
        self.assertRedirects(verifier.post(url, {
            'action': 'review', 'decision': ActivityReview.Decision.CORRECTION, 'notes': notes,
        }), url)
        correction = activity.reviews.get()
        self.assertContains(self.client.get(url), 'Reenviar a revisión')
        self.assertContains(self.client.get(url), '<strong data-approved-count>0</strong>', html=True)
        self.assertContains(self.client.get(reverse('performance:activity_list')), 'Corregir y reenviar')
        unchanged = self.client.post(url, self.payload(action='send', meta=meta.pk, review_revision=correction.pk))
        self.assertContains(unchanged, 'Actualiza los datos o reemplaza una foto')

        original_before = activity.evidence_items.get(photo_stage='antes').file.name
        original_after = activity.evidence_items.get(photo_stage='despues').file.name
        corrected = self.payload(action='send', meta=meta.pk, review_revision=correction.pk)
        self.assertRedirects(self.client.post(url, {**corrected, 'after': photo('nueva.png', 'red')}), url)
        activity.refresh_from_db()
        self.assertEqual(activity.code, original_code)
        self.assertEqual(activity.status, Activity.STATUS_PENDING)
        self.assertEqual(activity.evidence_items.get(photo_stage='antes').file.name, original_before)
        self.assertNotEqual(activity.evidence_items.get(photo_stage='despues').file.name, original_after)
        self.assertEqual(set(activity.evidence_items.values_list('review_status', flat=True)), {'pendiente'})
        self.assertContains(verifier.get(url), notes)
        self.assertContains(verifier.get(url), '<strong data-approved-count>0</strong>', html=True)

        approval = {'action': 'review', 'decision': ActivityReview.Decision.APPROVED, 'notes': 'Fotos verificadas.'}
        self.assertRedirects(verifier.post(url, approval), url)
        activity.refresh_from_db()
        self.assertEqual(activity.status, Activity.STATUS_PENDING)
        approval['review_revision'] = correction.pk
        self.assertRedirects(verifier.post(url, approval), url)
        self.assertRedirects(verifier.post(url, approval), url)
        activity.refresh_from_db()
        self.assertEqual(activity.status, ActivityReview.Decision.APPROVED)
        self.assertEqual(list(activity.reviews.values_list('decision', flat=True)), ['aprobada', 'correccion_solicitada'])
        self.assertEqual(set(activity.evidence_items.values_list('review_status', flat=True)), {'aprobada'})
        for viewer in (verifier, self.client):
            page = viewer.get(url)
            self.assertContains(page, '<strong data-approved-count>1</strong>', html=True)
            self.assertContains(page, 'Historial de revisión')
            self.assertContains(page, notes)

    def test_stale_author_request_cannot_resend_a_second_correction(self):
        activity, url = self.submit_optional('Correcciones consecutivas')
        verifier = self.verifier_client()
        review = {'action': 'review', 'decision': ActivityReview.Decision.CORRECTION, 'notes': 'Aclara la acción.'}
        self.assertRedirects(verifier.post(url, review), url)
        first = activity.reviews.get()
        payload = self.payload(
            action='send', review_revision=first.pk, evidence_mode=Activity.EvidenceMode.OPTIONAL,
            request_description='Correcciones consecutivas', action_taken='Acción actualizada',
        )
        self.assertRedirects(self.client.post(url, payload), url)
        self.assertRedirects(verifier.post(url, {**review, 'review_revision': first.pk}), url)
        self.assertRedirects(self.client.post(url, {**payload, 'action_taken': 'Solicitud antigua'}), url)
        activity.refresh_from_db()
        self.assertEqual(activity.status, ActivityReview.Decision.CORRECTION)
        self.assertEqual(activity.action_taken, 'Acción actualizada')
        self.assertEqual(activity.reviews.count(), 2)

    def test_registrar_can_only_choose_a_goal_for_their_position_and_period(self):
        position = Position.objects.create(name='Otro cargo')
        other_period = Period.objects.create(
            start_date=self.today - timedelta(days=365), end_date=self.today - timedelta(days=1),
            computable_days=200, status='cerrado', amber_threshold=70, collective_threshold=90,
        )
        url = reverse('performance:activity_create')
        foreign = self.make_goal(position=position)
        wrong_period = self.make_goal(period=other_period)
        for meta in (foreign, wrong_period):
            response = self.client.post(url, self.payload(meta=meta.pk))
            self.assertContains(response, 'Registro de actividad')
            self.assertIn('meta', response.context['form'].errors)
        self.assertFalse(Activity.objects.filter(employee=self.employee).exists())
