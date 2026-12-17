from collections import defaultdict

from decimal import Decimal

import openpyxl
from openpyxl.utils import get_column_letter
from openpyxl.styles import Font

from datetime import datetime
from datetime import timedelta

from rest_framework.permissions import IsAuthenticated
from rest_framework.filters import OrderingFilter
from rest_framework.viewsets import ModelViewSet
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework import status

from django.db.models import F
from django.http import HttpResponse

from apps.calendars.pagination import TimeEntryPagination
from apps.calendars.services.approval import get_approval_data, get_approvable_time_entries

from .utils import filter_time_entries_by_params, get_country, filter_report_by_params, filter_leaves_by_params
from .services.monitoring import get_monitoring_data
from .services.dashboard import get_dashboard_data
from .permissions import IsOwnerOrAdmin, IsTimeEntryApprover
from .serializers import *
from .models import *
from .helper import *


class CountrySettingsView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        country, error = get_country(request)

        if error:
            return error

        settings = CountrySettings.get_settings(country.id)
        serializer = CountrySettingsSerializer(settings)

        return Response(serializer.data)

    def patch(self, request):
        country, error = get_country(request)

        if error:
            return error

        settings = CountrySettings.get_settings(country.id)
        serializer = CountrySettingsSerializer(
            settings,
            data=request.data,
            partial=True
        )

        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data)

        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    def put(self, request):
        country, error = get_country(request)

        if error:
            return error

        settings = CountrySettings.get_settings(country.id)
        serializer = CountrySettingsSerializer(settings, data=request.data)

        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data)

        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class TimeEntryViewSet(ModelViewSet):
    queryset = TimeEntry.objects.all().select_related(
        'user',
        'country',
        'client',
        'project_code',
        'task_type',
        'task'
    )
    serializer_class = TimeEntryReadSerializer
    permission_classes = [IsAuthenticated, IsOwnerOrAdmin]
    pagination_class = TimeEntryPagination
    filter_backends = [OrderingFilter]

    ordering_fields = [
        'id',
        'date',
        'hours',
        'user_email',
        'user_country_code',
        'country_code',
        'user_department',
        'position',
        'position_priority',
        'detailed_grade',
        'grade_priority',
        'client_name',
        'project_department',
        'code',
        'project_service_line',
        'task_type_name',
        'task_name',
        'status_name',
        'is_approved',
    ]

    ordering = ['date', 'id']

    def destroy(self, request, *args, **kwargs):
        instance = self.get_object()

        validate_time_entry_period(instance.date)

        return super().destroy(request, *args, **kwargs)

    def get_serializer_class(self):
        if self.action in ['list', 'retrieve']:
            return TimeEntryReadSerializer

        return TimeEntryWriteSerializer

    def get_queryset(self):
        start_date = self.request.query_params.get('start_date')
        end_date = self.request.query_params.get('end_date')
        queryset = super().get_queryset()
        user = self.request.user

        if start_date and end_date:
            queryset = queryset.filter(date__gte=start_date, date__lte=end_date)

        queryset = queryset.filter(user=user.id)

        return self.annotate_time_entries(queryset)

    def perform_create(self, serializer):
        serializer.save(user=self.request.user)

    def get_serializer_context(self):
        return {'request': self.request}

    def paginate_queryset(self, queryset):
        if self.action == 'dashboard':
            return None

        return super().paginate_queryset(queryset)

    def _generate_excel(self, queryset, columns, headers, title, filename):
        workbook = openpyxl.Workbook()
        sheet = workbook.active
        sheet.title = title

        sheet.append(headers)

        for col in range(1, len(headers) + 1):
            sheet.cell(row=1, column=col).font = Font(bold=True)

        for row in queryset:
            sheet.append([row.get(col) for col in columns])

        for column_cells in sheet.columns:
            length = max(len(str(cell.value)) if cell.value else 0 for cell in column_cells)
            sheet.column_dimensions[get_column_letter(column_cells[0].column)].width = length + 2

        response = HttpResponse(
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        )
        response['Content-Disposition'] = f'attachment; filename={filename}.xlsx'

        workbook.save(response)

        return response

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

    def build_entry_group(self, entries, start_date, end_date):
        first_entry = entries[0]

        total_hours = sum(
            (Decimal(str(entry['hours'])) for entry in entries),
            Decimal('0')
        )

        return {
            'id': (
                f"{first_entry['id']}-"
                f"{start_date.isoformat()}-"
                f"{end_date.isoformat()}"
            ),
            'is_grouped': len(entries) > 1,
            'start_date': start_date,
            'end_date': end_date,
            'total_hours': float(total_hours),
            'entries': entries,
        }

    def group_time_entries(self, queryset, serialized_entries):
        entries_by_key = defaultdict(lambda: defaultdict(list))

        # Group entries by project code, task type, task and date.
        for obj, serialized in zip(queryset, serialized_entries):
            key = (
                obj.project_code_id,
                obj.task_type_id,
                obj.task_id,
            )

            entries_by_key[key][obj.date].append(serialized)

        groups = []

        for dates in entries_by_key.values():
            sorted_dates = sorted(dates)

            current_entries = []
            current_start_date = None
            previous_date = None

            for date in sorted_dates:
                daily_entries = dates[date]

                if (
                    previous_date is not None
                    and date != previous_date + timedelta(days=1)
                ):
                    groups.append(
                        self.build_entry_group(
                            current_entries,
                            current_start_date,
                            previous_date,
                        )
                    )

                    current_entries = []
                    current_start_date = None

                if current_start_date is None:
                    current_start_date = date

                current_entries.extend(daily_entries)
                previous_date = date

            if current_entries:
                groups.append(
                    self.build_entry_group(
                        current_entries,
                        current_start_date,
                        previous_date,
                    )
                )

        # Keep groups ordered by date, then by the first entry ID.
        groups.sort(
            key=lambda group: (
                group['start_date'],
                group['entries'][0]['id'],
            )
        )

        return {'groups': groups}

    def list(self, request, *args, **kwargs):
        queryset = self.get_queryset()
        queryset = filter_time_entries_by_params(request, queryset)
        queryset = self.filter_queryset(queryset)

        grouped = request.query_params.get('grouped', 'false').lower() == 'true'

        if not grouped:
            page = self.paginate_queryset(queryset)

            if page is not None:
                serializer = self.get_serializer(page, many=True)
                return self.get_paginated_response(serializer.data)

            serializer = self.get_serializer(queryset, many=True)
            return Response(serializer.data)

        serialized_entries = self.get_serializer(queryset, many=True).data

        grouped_data = self.group_time_entries(
            queryset,
            serialized_entries
        )

        page = self.paginate_queryset(grouped_data['groups'])

        if page is not None:
            return self.get_paginated_response(page)

        return Response(grouped_data)

    @action(
        detail=False,
        methods=['get'],
        url_path='my-project-codes',
    )
    def my_project_codes(self, request):
        project_codes = (
            self.get_queryset()
            .filter(project_code__isnull=False)
            .values(
                'project_code_id',
                code=F('project_code__code'),
            )
            .distinct()
            .order_by('code')
        )

        return Response(project_codes)

    @action(detail=False, methods=['get'])
    def report(self, request):
        queryset = TimeEntry.objects.all().select_related(
            'user',
            'country',
            'client',
            'project_code',
            'task_type',
            'task'
        )

        queryset = filter_report_by_params(request, queryset)
        queryset = self.annotate_time_entries(queryset)

        queryset = queryset.values(
            'id',
            'date',
            'user_email',
            'user_country_code',
            'country_code',
            'user_department',
            'position',
            'detailed_grade',
            'hours',
            'project_department',
            'client_name',
            'code',
            'project_service_line',
            'task_type_name',
            'task_name',
            'description',
            'status_name',
            'is_approved',
        )

        queryset = self.filter_queryset(queryset)

        format_type = request.query_params.get('export', 'json')

        if format_type == 'excel':
            return self._generate_excel(
                queryset=queryset, 
                columns=REPORT_COLUMNS, 
                headers=REPORT_HEADERS, 
                title='Timesheet Report', 
                filename='timesheet_report'
            )

        page = self.paginate_queryset(queryset)

        return self.get_paginated_response(page)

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
        )

        queryset = filter_leaves_by_params(request, queryset)
        queryset = self.annotate_time_entries(queryset)
        queryset = self.filter_queryset(queryset)

        # format_type = request.query_params.get('export', 'json')

        # if format_type == 'excel':
        #     return self._generate_excel(queryset)

        page = self.paginate_queryset(queryset)

        serializer = LeaveReportSerializer(page, many=True)

        return self.get_paginated_response(serializer.data)

    @action(detail=False, methods=['get'])
    def monitoring(self, request):
        start_date = datetime.strptime(request.query_params.get('start_date'), '%Y-%m-%d').date()
        end_date = datetime.strptime(request.query_params.get('end_date'), '%Y-%m-%d').date()
        country_id = request.query_params.get('country_id')

        data = get_monitoring_data(request, country_id, start_date, end_date)

        page = self.paginate_queryset(data)

        return self.get_paginated_response(page)

    @action(detail=False, methods=['get'])
    def dashboard(self, request):
        month = int(request.query_params.get('month'))
        year = int(request.query_params.get('year'))
        user = request.user

        data = get_dashboard_data(user, year, month)

        return Response(data)

    @action(
        detail=False,
        methods=['get'],
        url_path='approval',
        permission_classes=[
            IsAuthenticated,
            IsTimeEntryApprover,
        ],
    )
    def manager_approval(self, request):
        data = get_approval_data(request)

        page = self.paginate_queryset(data)

        return self.get_paginated_response(page)

    @action(
        detail=False,
        methods=['post'],
        url_path='approve',
        permission_classes=[
            IsAuthenticated,
            IsTimeEntryApprover,
        ],
    )
    def approve(self, request):
        ids = request.data.get('ids', [])

        if not isinstance(ids, list) or not ids:
            return Response(
                {'message': 'No time entries provided.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            ids = {int(pk) for pk in ids}
        except (TypeError, ValueError):
            return Response(
                {'message': 'Invalid time entry IDs.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        with transaction.atomic():
            entries = get_approvable_time_entries(
                request.user
            ).filter(id__in=ids)

            found_ids = set(
                entries
                .select_for_update()
                .values_list('id', flat=True)
            )

            if found_ids != ids:
                return Response(
                    {
                        'message': (
                            'Some time entries do not belong '
                            'to your approval scope.'
                        )
                    },
                    status=status.HTTP_403_FORBIDDEN,
                )

            updated_count = entries.filter(
                is_approved=False,
            ).update(
                is_approved=True,
            )

        return Response({'approved_count': updated_count})


class CalendarViewSet(ModelViewSet):
    queryset = Calendar.objects.all().select_related(
        'country',
    )
    serializer_class = CalendarSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = None

    @action(detail=False, methods=['get'], url_path='day-types')
    def day_types(self, request):
        return Response({
            'day_types': [
                {
                    'value': value, 
                    'label': label
                }
                for value, label in Calendar.DayType.choices
            ]
        })

    @action(detail=False, methods=['get'])
    def holidays(self, request):
        user = request.user

        filtered_queryset = Calendar.objects.filter(day_type=Calendar.DayType.HOLIDAY, country=user.country.id)

        serializer = self.get_serializer(filtered_queryset, many=True)

        return Response(serializer.data)

    @action(detail=False, methods=['get'], url_path='working-weekends')
    def working_weekends(self, request):
        user = request.user

        filtered_queryset = Calendar.objects.filter(day_type=Calendar.DayType.WORKING_WEEKEND, country=user.country.id)

        serializer = self.get_serializer(filtered_queryset, many=True)

        return Response(serializer.data)
