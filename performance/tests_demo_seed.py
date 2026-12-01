from io import StringIO
from unittest.mock import patch

from django.contrib.auth import authenticate
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings

from organization.models import Employee
from performance.models import Meta
from performance.registration import active_activity_reviewer
from performance.tests import MediaRootMixin


class DemoSeedTests(MediaRootMixin, TestCase):
    @override_settings(DEBUG=True)
    def test_demo_prepares_both_delegations_and_is_repeatable(self):
        password = 'Sgr-demo-test!26'
        with patch('performance.management.commands.seed_sgr.call_command') as migrate:
            for _ in range(2):
                call_command('seed_sgr', '--demo', password=password, verbosity=0, stdout=StringIO())
            self.assertEqual(migrate.call_count, 2)
            self.assertEqual(migrate.call_args.args, ('migrate',))
            self.assertFalse(migrate.call_args.kwargs['interactive'])

        funcionario = Employee.objects.get(user__username='funcionario_demo')
        centro = Employee.objects.get(user__username='verificador_demo')
        norte = authenticate(username='verificador_norte_demo', password=password)
        self.assertIsNotNone(norte)
        reviewer = active_activity_reviewer(norte)
        self.assertIsNotNone(reviewer)
        self.assertEqual(reviewer.delegation_id, funcionario.delegation_id)
        self.assertNotEqual(reviewer.delegation_id, centro.delegation_id)
        self.assertEqual(Meta.objects.filter(position=funcionario.position).count(), 1)

    @override_settings(DEBUG=False)
    def test_demo_requires_development_mode(self):
        with self.assertRaisesMessage(CommandError, 'La demo requiere SQLite y DEBUG=True.'):
            call_command('seed_sgr', '--demo', stdout=StringIO())
        self.assertFalse(Employee.objects.exists())
