from rest_framework import serializers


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
