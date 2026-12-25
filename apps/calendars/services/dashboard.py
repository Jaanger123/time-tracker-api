from calendar import monthrange

from datetime import date

from django.db.models import Sum, Q

from apps.reports.attendance_report import build_employment_periods
from apps.calendars.models import CountrySettings, TimeEntry
from apps.calendars.utils import get_working_days_list


def get_dashboard_data(user, year, month):
    start_date = date(year, month, 1)
    end_date = date(year, month, monthrange(year, month)[1])

    settings = CountrySettings.get_settings(user.country_id)

    daily_hours = settings.hours_per_day
    working_days = set(settings.working_days)

    # Get user's employment periods.
    histories = user.status_history.select_related(
        'status'
    ).order_by('started_at')

    employment_periods = build_employment_periods(histories)

    working_days_list = get_working_days_list(
        start_date,
        end_date,
        user.country_id,
        working_days
    )

    # Keep only working days when the user was employed.
    employee_working_days = [
        day
        for day in working_days_list
        if any(
            period_start <= day
            and (period_end is None or day <= period_end)
            for period_start, period_end in employment_periods
        )
    ]

    total_working_days = len(employee_working_days)
    expected_hours = total_working_days * daily_hours

    queryset = TimeEntry.objects.filter(
        user=user,
        date__range=(start_date, end_date)
    )

    totals = queryset.aggregate(
        total_hours=Sum('hours'),
        approved_hours=Sum(
            'hours',
            filter=Q(is_approved=True)
        ),
        not_approved_hours=Sum(
            'hours',
            filter=Q(is_approved=False)
        ),
    )

    total_hours = totals['total_hours'] or 0
    approved_hours = totals['approved_hours'] or 0
    not_approved_hours = totals['not_approved_hours'] or 0

    total_records = queryset.count()

    worked_days = (
        queryset.values_list('date', flat=True)
        .distinct()
        .count()
    )

    completion_rate = 0
    approved_completion_rate = 0
    not_approved_completion_rate = 0

    if expected_hours > 0:
        completion_rate = round(
            (total_hours / expected_hours) * 100,
            2
        )

        approved_completion_rate = round(
            (approved_hours / expected_hours) * 100,
            2
        )

        not_approved_completion_rate = round(
            (not_approved_hours / expected_hours) * 100,
            2
        )

    return {
        'total_hours': total_hours,
        'approved_hours': approved_hours,
        'not_approved_hours': not_approved_hours,
        'expected_hours': expected_hours,

        'completion_rate': completion_rate,
        'approved_completion_rate': approved_completion_rate,
        'not_approved_completion_rate': not_approved_completion_rate,

        'worked_days': worked_days,
        'total_working_days': total_working_days,
        'total_records': total_records,
    }