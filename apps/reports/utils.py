def filter_leaves_by_params(request, queryset):
    start_date = request.query_params.get('start_date')
    end_date = request.query_params.get('end_date')
    date = request.query_params.get('date')
    user_email = request.query_params.get('user_email')
    user_country_code = request.query_params.get('user_country_code')
    user_department = request.query_params.get('user_department')
    position = request.query_params.get('position')
    detailed_grade = request.query_params.get('detailed_grade')
    description = request.query_params.get('description')
    task_name = request.query_params.get('task_name')

    if start_date:
        queryset = queryset.filter(date__gte=start_date)

    if end_date:
        queryset = queryset.filter(date__lte=end_date)

    if date:
        queryset = queryset.filter(date=date)

    if user_email:
        queryset = queryset.filter(user__email__icontains=user_email)

    if user_department:
        queryset = queryset.filter(user__department__name__icontains=user_department)

    if user_country_code:
        queryset = queryset.filter(user__country__code__icontains=user_country_code)

    if position:
        queryset = queryset.filter(user__position__name__icontains=position)

    if detailed_grade:
        queryset = queryset.filter(user__grade__name__icontains=detailed_grade)

    if description:
        queryset = queryset.filter(description__icontains=description)

    if task_name:
        queryset = queryset.filter(task__name__icontains=task_name)

    return queryset