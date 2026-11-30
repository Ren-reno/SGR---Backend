from pathlib import PurePosixPath

from django.http import FileResponse, Http404

from performance.validators import ALLOWED_EXTENSIONS


def evidence_file_response(request, field_file, *, filename=None):
    extension = PurePosixPath(field_file.name).suffix.lower()
    unknown_type = extension not in ALLOWED_EXTENSIONS
    try:
        opened_file = field_file.open('rb')
    except FileNotFoundError as error:
        raise Http404 from error
    return FileResponse(
        opened_file,
        filename=filename or PurePosixPath(field_file.name).name,
        as_attachment=unknown_type or request.GET.get('download') == '1',
        content_type='application/octet-stream' if unknown_type else None,
        headers={
            'Cache-Control': 'private, no-store',
            'X-Content-Type-Options': 'nosniff',
        },
    )
