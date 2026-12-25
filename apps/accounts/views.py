from datetime import date, timedelta

from django.contrib.auth import get_user_model
from django.shortcuts import get_object_or_404
from django.db import transaction

from django.db.models import F, OuterRef, Subquery

from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework.generics import GenericAPIView
from rest_framework.filters import OrderingFilter
from rest_framework.viewsets import ModelViewSet
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework import filters
from rest_framework import status

from rest_framework_simplejwt.views import TokenObtainPairView

from django_filters.rest_framework import DjangoFilterBackend

from services.email_service import send_activation_email, send_reminder, send_message, send_email
from apps.calendars.utils import get_missing_days_for_user
from apps.accounts.pagination import UserPagination
from common.permissions import IsAdminRole
from common.utils import generate_excel
from .utils import generate_verification_code
from .filters import UserFilter
from .serializers import *
from .models import *


User = get_user_model()


class CustomTokenObtainPairView(TokenObtainPairView):
    serializer_class = CustomTokenObtainPairSerializer


class RoleViewSet(ModelViewSet):
    queryset = Role.objects.all()
    serializer_class = RoleSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = None


class PositionViewSet(ModelViewSet):
    queryset = Position.objects.all()
    serializer_class = PositionSerializer
    pagination_class = None

    def get_permissions(self):
        if self.action in ['list', 'retrieve']:
            return [IsAuthenticated()]

        return [IsAdminRole()]

    @action(detail=False, methods=['post'])
    def reorder(self, request):
        ids = request.data.get('ids')

        if not isinstance(ids, list) or not ids:
            raise ValidationError({'ids': 'A non-empty list of IDs is required.'})

        positions = list(Position.objects.filter(id__in=ids))

        if len(positions) != len(ids) or len(set(ids)) != len(ids):
            raise ValidationError({'ids': 'Invalid or duplicate position IDs.'})

        positions_by_id = {position.id: position for position in positions}

        with transaction.atomic():
            for priority, position_id in enumerate(ids, start=1):
                positions_by_id[position_id].priority = priority

            Position.objects.bulk_update(positions, ['priority'])

        return Response({'detail': 'Positions reordered successfully.'})


class GradeViewSet(ModelViewSet):
    queryset = Grade.objects.all().select_related(
        'position'
    )
    serializer_class = GradeReadSerializer
    pagination_class = None

    def get_permissions(self):
        if self.action in ['list', 'retrieve']:
            return [IsAuthenticated()]

        return [IsAdminRole()]

    def get_serializer_class(self):
        if self.action in ['list', 'retrieve']:
            return GradeReadSerializer

        return GradeCreateSerializer

    @action(detail=False, methods=['post'])
    def reorder(self, request):
        position_id = request.data.get('position_id')
        ids = request.data.get('ids')

        if position_id is None:
            raise ValidationError({'position_id': 'Position ID is required.'})

        if not isinstance(ids, list) or not ids:
            raise ValidationError({'ids': 'A non-empty list of IDs is required.'})

        grades = list(
            Grade.objects.filter(position_id=position_id, id__in=ids)
        )

        if len(grades) != len(ids) or len(set(ids)) != len(ids):
            raise ValidationError({
                'ids': 'Invalid or duplicate grade IDs for this position.'
            })

        grades_by_id = {grade.id: grade for grade in grades}

        with transaction.atomic():
            for priority, grade_id in enumerate(ids, start=1):
                grades_by_id[grade_id].priority = priority

            Grade.objects.bulk_update(grades, ['priority'])

        return Response({'detail': 'Grades reordered successfully.'})


class DepartmentViewSet(ModelViewSet):
    queryset = Department.objects.all()
    serializer_class = DepartmentSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = None


class DepartmentRoleViewSet(ModelViewSet):
    queryset = DepartmentRole.objects.all()
    serializer_class = DepartmentRoleSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = None

    filter_backends = [OrderingFilter]
    ordering_fields = ['id']
    ordering = ['id']


class CountryViewSet(ModelViewSet):
    queryset = Country.objects.all()
    serializer_class = CountrySerializer
    permission_classes = [IsAuthenticated]
    pagination_class = None

    def get_serializer_class(self):
        if self.action == 'retrieve':
            return CountryDetailSerializer

        return CountrySerializer


class ActivateUserAPIView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = ActivateUserSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        email = serializer.validated_data['email']
        activation_code = serializer.validated_data['activation_code']

        user = User.objects.filter(email=email).first()

        if user and user.is_active:
            return Response(
                {'message': 'Your account is already activated.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        if not user or user.activation_code != activation_code:
            return Response(
                {'message': 'Invalid email or activation code.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        user.set_password(serializer.validated_data['password'])
        user.is_active = True
        user.activation_code = None
        user.save()

        active_status = UserStatus.objects.get(
            name=UserStatus.ACTIVE
        )

        create_user_status_history(
            user=user,
            status=active_status,
            started_at=date.today()
        )

        return Response({'message': 'Account activated'})


class LogoutView(GenericAPIView):
	serializer_class = LogoutSerializer
	permission_classes = [IsAuthenticated]

	def post(self, request):
		serializer = self.serializer_class(data=request.data)
		serializer.is_valid(raise_exception=True)
		serializer.save()

		return Response({'message': 'Successfully logged out'}, status.HTTP_200_OK)


class ForgotPasswordAPIView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = ForgotPasswordSerializer(
            data=request.data
        )
        serializer.is_valid(raise_exception=True)

        user = User.objects.filter(
            email=serializer.validated_data['email'].lower()
        ).first()

        if user:
            code = generate_verification_code()

            user.password_reset_code = code
            user.password_reset_expires_at = (
                timezone.now() + timedelta(minutes=15)
            )
            user.save()

            send_email(
                user.email,
                'Password Reset',
                f'Your password reset code is: {code}'
            )

        return Response({
            'message':
            'If an account exists, a reset code has been sent.'
        })


class ResetPasswordAPIView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = ResetPasswordSerializer(
            data=request.data
        )
        serializer.is_valid(raise_exception=True)

        user = get_object_or_404(
            User,
            email=serializer.validated_data['email'].lower(),
        )

        if (
            user.password_reset_code !=
            serializer.validated_data['code']
        ):
            return Response(
                {
                    'message':
                    'Invalid reset code.'
                },
                status=400,
            )

        if (
            not user.password_reset_expires_at
            or timezone.now() >
            user.password_reset_expires_at
        ):
            return Response(
                {
                    'message':
                    'Reset code expired.'
                },
                status=400,
            )

        user.set_password(
            serializer.validated_data['password']
        )

        user.password_reset_code = None
        user.password_reset_expires_at = None

        user.save()

        return Response({
            'message':
            'Password changed successfully.'
        })


class UserStatusViewSet(ModelViewSet):
    queryset = UserStatus.objects.all()
    serializer_class = UserStatusSerializer
    permission_classes = [IsAdminRole]
    pagination_class = None


class UserStatusHistoryViewSet(ModelViewSet):
    queryset = UserStatusHistory.objects.all()
    serializer_class = UserStatusHistorySerializer
    permission_classes = [IsAdminRole]
    pagination_class = None


class UserViewSet(ModelViewSet):
    queryset = User.objects.all().select_related(
        'role', 
        'position', 
        'grade', 
        'department', 
        'department_role', 
        'country',
        'status',
    ).order_by(
        'position__priority',
        'grade__priority',
        'first_name',
        'last_name',
    )
    serializer_class = UserReadSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = UserPagination

    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_class = UserFilter
    ordering_fields = [
        'first_name', 
        'last_name', 
        'email', 
        'position_priority',
        'grade_priority',
        'department_name', 
        'department_role_name', 
        'country_code',
        'role_name',
        'status_name',
    ]

    def _export_excel(self, queryset):
        columns = [
            'first_name',
            'last_name',
            'email',
            'status_name',
            'phone_number',
            'role_name',
            'position_name',
            'grade_name',
            'department_name',
            'department_role_name',
            'country_code',
            'hired',
            'fired',
        ]

        headers = [
            'First Name',
            'Last Name',
            'Email',
            'Status',
            'Phone Number',
            'Role',
            'Position',
            'Grade',
            'Department',
            'Department Role',
            'Country',
            'Hired',
            'Fired',
        ]

        return generate_excel(queryset, 'Users', columns, headers)

    def list(self, request, *args, **kwargs):
        queryset = self.filter_queryset(self.get_queryset())

        export_type = request.query_params.get('export')

        if export_type == 'excel':
            return self._export_excel(queryset)

        page = self.paginate_queryset(queryset)
        serializer = self.get_serializer(page, many=True)

        return self.get_paginated_response(serializer.data)

    def get_queryset(self):
        queryset = super().get_queryset()

        latest_status_date = (
            UserStatusHistory.objects
            .filter(user=OuterRef('pk'))
            .order_by('-started_at', '-id')
            .values('started_at')[:1]
        )

        latest_grade_date = (
            UserGradeHistory.objects
            .filter(user=OuterRef('pk'))
            .order_by('-started_at', '-id')
            .values('started_at')[:1]
        )

        hired_date = (
            UserStatusHistory.objects
            .filter(
                user=OuterRef('pk'),
                status__name=UserStatus.REGISTERED,
            )
            .order_by('started_at', 'id')
            .values('started_at')[:1]
        )

        fired_date = (
            UserStatusHistory.objects
            .filter(
                user=OuterRef('pk'),
                status__name=UserStatus.FIRED,
            )
            .order_by('-started_at', '-id')
            .values('started_at')[:1]
        )

        return queryset.annotate(
            position_name=F('position__name'),
            position_priority=F('position__priority'),
            grade_name=F('grade__name'),
            grade_priority=F('grade__priority'),
            department_name=F('department__name'),
            department_role_name=F('department_role__name'),
            country_code=F('country__code'),
            role_name=F('role__name'),
            status_name=F('status__name'),
            status_started_at=Subquery(latest_status_date),
            grade_started_at=Subquery(latest_grade_date),
            hired=Subquery(hired_date),
            fired=Subquery(fired_date),
        )

    def get_serializer_class(self):
        if self.action == 'create':
            return UserCreateSerializer

        if self.action in ['update', 'partial_update']:
            return UserUpdateSerializer

        return UserReadSerializer

    def get_permissions(self):
        if self.action in ['list', 'retrieve', 'me', 'managers']:
            return [IsAuthenticated()]

        return [IsAdminRole()]

    def perform_create(self, serializer):
        user = serializer.save()
        send_activation_email(user)

    @action(detail=False, methods=['get'])
    def supervisors(self, request):
        supervisors = User.objects.filter(
            department_role__name__in=[
                DepartmentRole.MANAGING_PARTNER,
                DepartmentRole.PARTNER,
                DepartmentRole.MANAGER,
            ]
        ).order_by(
            'position__priority',
            'grade__priority',
            'first_name',
            'last_name',
        )
        serializer = UserReadSerializer(supervisors, many=True)

        return Response(serializer.data)

    @action(detail=False, methods=['get'])
    def me(self, request):
        serializer = UserReadSerializer(request.user)

        return Response(serializer.data)

    @action(detail=True, methods=['get'], url_path='grade-history')
    def grade_history(self, request, pk=None):
        user = self.get_object()

        queryset = (
            user.grade_history
            .select_related('position', 'grade')
            .order_by('-started_at')
        )

        serializer = UserGradeHistorySerializer(queryset, many=True)

        return Response(serializer.data)

    @action(detail=False, methods=['post'], url_path='send-reminders')
    def send_reminders(self, request):
        serializer = SendRemindersSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        not_sent = []

        start_date = serializer.validated_data['start_date']
        end_date = serializer.validated_data['end_date']

        for email in serializer.validated_data['emails']:
            user = User.objects.filter(email=email).first()

            if not user:
                not_sent.append(email)
                continue

            missing_days = get_missing_days_for_user(
                user=user,
                start_date=start_date,
                end_date=end_date,
            )

            if not missing_days:
                continue

            try:
                send_reminder.delay(
                    email=user.email,
                    first_name=user.first_name,
                    last_name=user.last_name,
                    missing_days=missing_days,
                    start_date=start_date,
                    end_date=end_date,
                )
            except Exception:
                not_sent.append(email)

        message = 'Reminders sent successfully'

        if not_sent:
            message += f', except: {not_sent}'

        return Response({'message': message}, status.HTTP_200_OK)

    @action(detail=False, methods=['post'], url_path='send-message')
    def send_message(self, request):
        serializer = SendEmailSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        send_message(
            serializer.validated_data['email'], 
            serializer.validated_data['subject'], 
            serializer.validated_data['body']
        )

        return Response({'message': 'Email sent successfully'}, status.HTTP_200_OK)
