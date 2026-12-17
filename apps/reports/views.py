from datetime import timedelta

from rest_framework.permissions import IsAuthenticated
from rest_framework.viewsets import GenericViewSet
from rest_framework.decorators import action

from .attendance_report import build_attendance_report
from .attendance_excel import export_attendance_excel
from .project_hours_report import build_project_hours_report
from .project_hours_excel import export_project_hours_excel
from .pagination import ReportPagination
from .serializers import *


class ReportViewSet(GenericViewSet):
    permission_classes = [IsAuthenticated]
    pagination_class = ReportPagination

    @action(detail=False, methods=['get'])
    def attendance(self, request):
        serializer = AttendanceReportSerializer(
            data=request.query_params
        )
        serializer.is_valid(raise_exception=True)

        start_date = serializer.validated_data['start_date']
        end_date = serializer.validated_data['end_date']

        report_days = [
            start_date + timedelta(days=i)
            for i in range((end_date - start_date).days + 1)
        ]

        report = build_attendance_report(
            country_id=serializer.validated_data['country_id'],
            report_start=start_date,
            report_end=end_date,
        )

        format_type = request.query_params.get('export', 'json')

        if format_type == 'excel':
            return export_attendance_excel(report, report_days)

        page = self.paginate_queryset(report['report'])

        return self.get_paginated_response(page)

    @action(
        detail=False,
        methods=['get'],
        url_path='project-hours',
    )
    def project_hours(self, request):
        serializer = ProjectHoursReportSerializer(
            data=request.query_params
        )
        serializer.is_valid(raise_exception=True)

        data = serializer.validated_data

        report = build_project_hours_report(
            start_date=data['start_date'],
            end_date=data['end_date'],
        )

        export = request.query_params.get(
            'export',
            'json',
        )

        if export == 'excel':
            return export_project_hours_excel(
                report=report,
                start_date=data['start_date'],
                end_date=data['end_date'],
            )

        page = self.paginate_queryset(report)

        return self.get_paginated_response(page)
