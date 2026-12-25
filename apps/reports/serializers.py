from pathlib import Path

from rest_framework import serializers

from apps.calendars.models import TimeEntry


class LeaveReportSerializer(serializers.ModelSerializer):
    hours = serializers.DecimalField(
        max_digits=3,
        decimal_places=1,
        coerce_to_string=False,
    )
    user_email = serializers.CharField(source='user.email')
    user_country_code = serializers.CharField(source='user.country.code')
    user_department = serializers.CharField(source='user.department.name')
    position = serializers.CharField(source='user.position.name')
    detailed_grade = serializers.CharField(source='user.grade.name')
    task_type = serializers.CharField(source='task_type.name')
    task = serializers.CharField(source='task.name')
    leave_document = serializers.SerializerMethodField()

    class Meta:
        model = TimeEntry
        fields = [
            'date',
            'user_email',
            'user_country_code',
            'user_department',
            'position',
            'detailed_grade',
            'task_type',
            'task',
            'hours',
            'description',
            'leave_document',
            'is_approved',
        ]

    def get_country(self, obj):
        return obj.country.code if obj.country else None

    def get_leave_document(self, obj):
        if not obj.leave_document:
            return None

        return {
            'id': obj.leave_document.id,
            'name': (
                obj.leave_document.original_filename
                or Path(obj.leave_document.file.name).name
            ),
            'url': obj.leave_document.file.url,
        }


class AttendanceReportSerializer(serializers.Serializer):
    country_id = serializers.IntegerField()
    start_date = serializers.DateField()
    end_date = serializers.DateField()

    def validate(self, attrs):
        start = attrs['start_date']
        end = attrs['end_date']

        if start > end:
            raise serializers.ValidationError(
                '\'start_date\' cannot be after \'end_date\'.'
            )

        if start.year != end.year or start.month != end.month:
            raise serializers.ValidationError(
                'Report must be generated for a single month.'
            )

        return attrs


class ProjectHoursReportSerializer(serializers.Serializer):
    start_date = serializers.DateField()
    end_date = serializers.DateField()

    def validate(self, attrs):
        start_date = attrs['start_date']
        end_date = attrs['end_date']

        if start_date > end_date:
            raise serializers.ValidationError(
                '\'start_date\' cannot be greater than \'end_date\'.'
            )

        if (
            start_date.year != end_date.year
            or start_date.month != end_date.month
        ):
            raise serializers.ValidationError(
                'Report period must be within one month.'
            )

        return attrs
