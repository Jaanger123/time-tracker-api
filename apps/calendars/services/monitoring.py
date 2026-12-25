from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db.models import Sum, Max, Q, F, Prefetch

from apps.reports.attendance_report import build_employment_periods
from apps.calendars.utils import get_working_days_list, filter_monitoring_by_params, calculate_missing_days, get_entries_by_user
from apps.calendars.constants import START_STATUSES, END_STATUSES
from apps.calendars.models import CountrySettings
from apps.accounts.models import UserStatus, UserStatusHistory


User = get_user_model()


def calculate_required_hours(
    working_days_list,
    employment_periods,
    daily_hours,
):
    required_days = [
        day
        for day in working_days_list
        if any(
            period_start <= day
            and (period_end is None or day <= period_end)
            for period_start, period_end in employment_periods
        )
    ]

    return len(required_days) * daily_hours, required_days

def get_monitoring_data(request, country_id, start_date, end_date):
    settings = CountrySettings.get_settings(country_id)
    daily_hours = settings.hours_per_day
    working_days = set(settings.working_days)

    histories_queryset = (
        UserStatusHistory.objects
        .select_related('status')
        .order_by('started_at')
    )

    queryset = (
        User.objects
        .filter(
            country=country_id,
            status__name=UserStatus.ACTIVE
        )
        .prefetch_related(
            Prefetch(
                'status_history',
                queryset=histories_queryset,
            )
        )
        .annotate(
            total_hours=Sum(
                'time_entries__hours',
                filter=Q(
                    time_entries__date__range=(start_date, end_date),
                )
            ),
            last_updated=Max(
                'time_entries__updated_at',
                filter=Q(
                    time_entries__date__range=(start_date, end_date),
                )
            )
        )
        .order_by(
            'position__priority',
            'grade__priority',
            'email',
        )
    )

    entries_by_user = get_entries_by_user(country_id, start_date, end_date)
    working_days_list = get_working_days_list(start_date, end_date, country_id, working_days)
    data = []

    for user in queryset:
        employment_periods = build_employment_periods(
            user.status_history.all()
        )

        # Skip users who were not employed during the reporting period.
        is_employed = any(
            period_start <= end_date
            and (period_end is None or period_end >= start_date)
            for period_start, period_end in employment_periods
        )

        if not is_employed:
            continue

        required_hours, employee_working_days = calculate_required_hours(
            working_days_list=working_days_list,
            employment_periods=employment_periods,
            daily_hours=daily_hours,
        )

        user_entries = entries_by_user.get(user.id, {})

        missing_days = calculate_missing_days(
            user_entries=user_entries,
            working_days_list=employee_working_days,
            daily_hours=daily_hours,
        )

        total_hours = user.total_hours or 0
        completion = (
            total_hours / required_hours
            if required_hours > 0 else 0
        )

        data.append({
            'user_id': user.id,
            'user_email': user.email,
            'first_name': user.first_name,
            'last_name': user.last_name,
            'total_hours': total_hours,
            'last_updated': user.last_updated,
            'required_hours': required_hours,
            'completion': round(completion * 100, 2),
            'missing_days': missing_days,
            'missing_days_count': len(missing_days),
        })


    return filter_monitoring_by_params(request, data)