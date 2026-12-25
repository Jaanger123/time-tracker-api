from datetime import timedelta

from django.db.models import F

from rest_framework.permissions import IsAuthenticated
from rest_framework.viewsets import GenericViewSet
from rest_framework.decorators import action

from apps.calendars.models import TimeEntry, TaskType

from .attendance_report import build_attendance_report
from .attendance_excel import export_attendance_excel
from .project_hours_report import build_project_hours_report
from .project_hours_excel import export_project_hours_excel
from .utils import filter_leaves_by_params
from .pagination import ReportPagination
from .serializers import *


class ReportViewSet(GenericViewSet):
    permission_classes = [IsAuthenticated]
    pagination_class = ReportPagination

    def annotate_time_entries(self, queryset):
        return queryset.annotate(
            user_email=F('user__email'),
            user_country_code=F('user__country__code'),
            country_code=F('country__code'),
            user_department=F('user__department__name'),
            position=F('user__position__name'),
            position_priority=F('user__position__priority'),
            detailed_grade=F('user__grade__name'),
            grade_priority=F('user__grade__priority'),
            client_name=F('client__name'),
            project_department=F('project_code__project__department__name'),
            code=F('project_code__code'),
            project_service_line=F('project_code__project__service_line__name'),
            task_type_name=F('task_type__name'),
            task_name=F('task__name'),
            status_name=F('user__status__name'),
        )

    @action(detail=False, methods=['get'])
    def leaves(self, request):
        queryset = (
            TimeEntry.objects
            .select_related(
                'user',
                'country',
                'client',
                'task_type',
                'task'
            )
            .filter(task_type__name=TaskType.LEAVE)
            .order_by(
                'user__position__priority',
                'user__grade__priority',
                'user__email'
            )
        )

        queryset = filter_leaves_by_params(request, queryset)
        queryset = self.annotate_time_entries(queryset)
        queryset = self.filter_queryset(queryset)

        page = self.paginate_queryset(queryset)

        serializer = LeaveReportSerializer(page, many=True)

        return self.get_paginated_response(serializer.data)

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
