from _core.authentications import CookieJWTAuthentication
from _core.permissions import IsAuthenticatedNotViewer, IsOperator
from areas.models import Area
from queue_entries.filters import QueueEntryFilter
from queue_entries.models import QueueEntry

from rest_framework.views import APIView

from queue_entries.stats import estimate_wait_on_arrival, get_today_status
from .services import (
    confirm_queue_entry_details,
    move_to_yard,
    start_operation,
    await_conclusion,
    finish_queue_entry,
    cancel_queue_entry,
    set_status,
    normalize_queue,
    clear_order,
    new_order,
    set_order,
    finish_operation_directly,
    change_area,
)

from .serializers import (
    QueueEntryAwaitingNFSerializer,
    QueueEntrySerializer,
    QueueEntryPublicSerializer,
    QueueEntryFullEditSerializer,
)
from rest_framework.generics import (
    GenericAPIView,
    ListCreateAPIView,
    RetrieveAPIView,
    ListAPIView,
)
from rest_framework.exceptions import ValidationError
from rest_framework.parsers import FormParser, MultiPartParser, JSONParser
from rest_framework.response import Response
from rest_framework.permissions import AllowAny, IsAdminUser, IsAuthenticated
from django.shortcuts import get_object_or_404
from users.models import User


from rest_framework.generics import RetrieveUpdateAPIView
from _core.permissions import IsOwningCompanyOrStaff
from .serializers import QueueEntryScheduleEditSerializer

from django.http import HttpResponse
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework.filters import OrderingFilter, SearchFilter
from .exports import build_queue_entries_workbook


class QueueEntryScheduleUpdateView(RetrieveUpdateAPIView):
    authentication_classes = [CookieJWTAuthentication]
    permission_classes = [IsOwningCompanyOrStaff]
    parser_classes = [JSONParser, FormParser, MultiPartParser]
    serializer_class = QueueEntryScheduleEditSerializer
    lookup_url_kwarg = "queue_entry_id"

    def get_queryset(self):
        return QueueEntry.objects.filter(status=QueueEntry.Status.SCHEDULED)

    def perform_update(self, serializer):
        if serializer.instance.status != QueueEntry.Status.SCHEDULED:
            raise ValidationError({"status": "Only scheduled entries can be edited."})
        serializer.save()


class QueueEntryListCreateView(ListCreateAPIView):
    authentication_classes = [CookieJWTAuthentication]

    queryset = QueueEntry.objects.all()
    serializer_class = QueueEntrySerializer
    filterset_class = QueueEntryFilter

    ordering_fields = ["created_at", "start_time", "end_time", "queue_order"]
    search_fields = ["truck_plate", "truck_driver", "truck_cpf", "company_name"]

    def get_permissions(self):
        if self.request.method == "POST":
            return [IsAuthenticatedNotViewer()]
        return [AllowAny()]

    def _is_live_request(self):
        return (
            self.request.method == "GET"
            and self.request.query_params.get("live") == "true"
        )

    def _is_staff(self):
        user = self.request.user
        return user.is_authenticated and (
            user.is_superuser
            or user.role in (User.Role.ADMIN, User.Role.OPERATOR, User.Role.VIEWER)
        )

    def get_queryset(self):
        user = self.request.user
        queryset = QueueEntry.objects.all()

        if (
            user.is_authenticated
            and user.role == User.Role.COMPANY
            and not self._is_live_request()
        ):
            if not user.company:
                return queryset.none()
            return queryset.filter(company_name=user.company.name)

        return queryset

    def get_serializer_class(self):
        user = self.request.user

        if self._is_staff():
            return QueueEntrySerializer

        if (
            user.is_authenticated
            and user.role == User.Role.COMPANY
            and not self._is_live_request()
        ):
            return QueueEntrySerializer

        return QueueEntryPublicSerializer

    def perform_create(self, serializer):
        serializer.save(registered_by=self.request.user)


class QueueEntryConfirmView(GenericAPIView):
    authentication_classes = [CookieJWTAuthentication]
    permission_classes = [IsOperator | IsAdminUser]
    queryset = QueueEntry.objects.all()
    serializer_class = QueueEntrySerializer
    lookup_url_kwarg = "queue_entry_id"

    def patch(self, request, *args, **kwargs):
        queue_entry = self.get_object()

        area = None
        area_id = request.data.get("area")
        if area_id:
            area = get_object_or_404(Area, pk=area_id)

        job = request.data.get("job")
        photo = request.FILES.get("photo")
        document_photo = request.FILES.get("document_photo")
        document_file = request.FILES.get("document_file")

        confirm_queue_entry_details(
            queue_entry,
            area=area,
            job=job,
            photo=photo,
            document_photo=document_photo,
            document_file=document_file,
        )

        serializer = self.get_serializer(queue_entry)
        return Response(serializer.data)


class QueueEntryMoveToYardView(GenericAPIView):
    authentication_classes = [CookieJWTAuthentication]
    permission_classes = [IsAdminUser | IsOperator]
    queryset = QueueEntry.objects.all()
    serializer_class = QueueEntrySerializer
    lookup_url_kwarg = "queue_entry_id"

    def patch(self, request, *args, **kwargs):
        queue_entry = self.get_object()
        move_to_yard(queue_entry)

        estimate = estimate_wait_on_arrival(queue_entry)

        serializer = self.get_serializer(queue_entry)
        response_data = serializer.data
        response_data["estimate"] = estimate

        return Response(response_data)


class QueueEntryStartOperationView(GenericAPIView):
    authentication_classes = [CookieJWTAuthentication]
    permission_classes = [IsOperator | IsAdminUser]
    queryset = QueueEntry.objects.all()
    serializer_class = QueueEntrySerializer
    lookup_url_kwarg = "queue_entry_id"

    def patch(self, request, *args, **kwargs):
        queue_entry = self.get_object()
        start_operation(queue_entry)

        serializer = self.get_serializer(queue_entry)
        return Response(serializer.data)


class QueueEntryAwaitConclusionView(GenericAPIView):
    authentication_classes = [CookieJWTAuthentication]
    permission_classes = [IsOperator | IsAdminUser]
    queryset = QueueEntry.objects.all()
    serializer_class = QueueEntrySerializer
    lookup_url_kwarg = "queue_entry_id"

    def patch(self, request, *args, **kwargs):
        queue_entry = self.get_object()
        await_conclusion(queue_entry)

        serializer = self.get_serializer(queue_entry)
        return Response(serializer.data)


class QueueEntryFinishView(GenericAPIView):
    authentication_classes = [CookieJWTAuthentication]
    permission_classes = [IsOperator | IsAdminUser]
    queryset = QueueEntry.objects.all()
    serializer_class = QueueEntrySerializer
    lookup_url_kwarg = "queue_entry_id"

    def patch(self, request, *args, **kwargs):
        queue_entry = self.get_object()
        finish_queue_entry(queue_entry)

        serializer = self.get_serializer(queue_entry)
        return Response(serializer.data)


class QueueEntryCancelView(GenericAPIView):
    authentication_classes = [CookieJWTAuthentication]
    permission_classes = [IsOperator | IsAdminUser]
    queryset = QueueEntry.objects.all()
    serializer_class = QueueEntrySerializer
    lookup_url_kwarg = "queue_entry_id"

    def patch(self, request, *args, **kwargs):
        queue_entry = self.get_object()
        cancel_queue_entry(queue_entry)

        serializer = self.get_serializer(queue_entry)
        return Response(serializer.data)


class QueueEntrySetStatusView(GenericAPIView):
    authentication_classes = [CookieJWTAuthentication]
    permission_classes = [IsOperator | IsAdminUser]
    queryset = QueueEntry.objects.all()
    serializer_class = QueueEntrySerializer
    lookup_url_kwarg = "queue_entry_id"

    def patch(self, request, *args, **kwargs):
        queue_entry = self.get_object()

        new_status = request.data.get("status")
        if not new_status:
            raise ValidationError({"status": "This field is required."})

        area = None
        area_id = request.data.get("area")
        if area_id:
            area = get_object_or_404(Area, pk=area_id)

        job = request.data.get("job")
        photo = request.FILES.get("photo")
        document_photo = request.FILES.get("document_photo")
        document_file = request.FILES.get("document_file")

        set_status(
            queue_entry,
            new_status,
            area=area,
            job=job,
            photo=photo,
            document_photo=document_photo,
            document_file=document_file,
        )

        serializer = self.get_serializer(queue_entry)
        return Response(serializer.data)


class QueueEntryClearOrderView(GenericAPIView):
    authentication_classes = [CookieJWTAuthentication]
    permission_classes = [IsOperator | IsAdminUser]
    queryset = QueueEntry.objects.all()
    serializer_class = QueueEntrySerializer
    lookup_url_kwarg = "queue_entry_id"

    def patch(self, request, *args, **kwargs):
        queue_entry = self.get_object()
        clear_order(queue_entry)

        serializer = self.get_serializer(queue_entry)
        return Response(serializer.data)


class QueueEntryNewOrderView(GenericAPIView):
    authentication_classes = [CookieJWTAuthentication]
    permission_classes = [IsAdminUser | IsOperator]
    queryset = QueueEntry.objects.all()
    serializer_class = QueueEntrySerializer
    lookup_url_kwarg = "queue_entry_id"

    def patch(self, request, *args, **kwargs):
        queue_entry = self.get_object()
        new_order(queue_entry)

        serializer = self.get_serializer(queue_entry)
        return Response(serializer.data)


class QueueEntrySetOrderView(GenericAPIView):
    authentication_classes = [CookieJWTAuthentication]
    permission_classes = [IsOperator | IsAdminUser]
    queryset = QueueEntry.objects.all()
    serializer_class = QueueEntrySerializer
    lookup_url_kwarg = "queue_entry_id"

    def patch(self, request, *args, **kwargs):
        queue_entry = self.get_object()
        order = int(kwargs["queue_order"])
        if order < 1:
            raise ValidationError(
                {"queue_order": "Queue order must be greater than or equal to 1."}
            )
        set_order(queue_entry, order)

        serializer = self.get_serializer(queue_entry)
        return Response(serializer.data)


class QueueEntryNormalizeView(GenericAPIView):
    authentication_classes = [CookieJWTAuthentication]
    permission_classes = [IsOperator | IsAdminUser]
    queryset = QueueEntry.objects.all()
    serializer_class = QueueEntrySerializer

    def patch(self, request, *args, **kwargs):
        area_id = request.data.get("area") or request.query_params.get("area")
        if not area_id:
            raise ValidationError({"area": "This field is required."})

        area = get_object_or_404(Area, pk=area_id)
        normalize_queue(area)

        entries = QueueEntry.objects.filter(
            status=QueueEntry.Status.ON_YARD,
            area=area,
        ).order_by("queue_order")

        serializer = self.get_serializer(entries, many=True)
        return Response(serializer.data)


class QueueEntryTodayStatsView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = [CookieJWTAuthentication]

    def get(self, request):
        area_id = request.query_params.get("area")
        if not area_id:
            raise ValidationError({"area": "This field is required."})
        area = get_object_or_404(Area, pk=area_id)
        return Response(get_today_status(area))


class QueueEntryEstimateView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = [CookieJWTAuthentication]

    def get(self, request, queue_entry_id):
        entry = get_object_or_404(QueueEntry, id=queue_entry_id)
        result = estimate_wait_on_arrival(entry)

        if result is None:
            return Response(
                {
                    "message": "Estimativa não disponível para este status.",
                    "estimated_minutes": None,
                }
            )

        return Response(result)


class QueueEntryDetailView(RetrieveAPIView):
    permission_classes = [AllowAny]
    authentication_classes = [CookieJWTAuthentication]

    queryset = QueueEntry.objects.all()
    permission_classes = [AllowAny]
    lookup_url_kwarg = "queue_entry_id"

    def get_object(self):
        if not hasattr(self, "_object"):
            self._object = super().get_object()
        return self._object

    def get_serializer_class(self):
        user = self.request.user
        obj = self.get_object()

        if user and user.is_authenticated:
            if user.is_superuser or user.role in (
                User.Role.ADMIN,
                User.Role.OPERATOR,
                User.Role.VIEWER,
            ):
                return QueueEntrySerializer

            if (
                user.role == User.Role.COMPANY
                and user.company
                and obj.company_name == user.company.name
            ):
                return QueueEntrySerializer

        return QueueEntryPublicSerializer


class QueueEntryFinishDirectlyView(GenericAPIView):
    authentication_classes = [CookieJWTAuthentication]
    permission_classes = [IsAdminUser | IsOperator]
    queryset = QueueEntry.objects.all()
    serializer_class = QueueEntrySerializer
    lookup_url_kwarg = "queue_entry_id"

    def patch(self, request, *args, **kwargs):
        queue_entry = self.get_object()
        finish_operation_directly(queue_entry)

        serializer = self.get_serializer(queue_entry)
        return Response(serializer.data)


class QueueEntryChangeAreaView(GenericAPIView):
    authentication_classes = [CookieJWTAuthentication]
    permission_classes = [IsAdminUser | IsOperator]
    queryset = QueueEntry.objects.all()
    serializer_class = QueueEntrySerializer
    lookup_url_kwarg = "queue_entry_id"

    def patch(self, request, *args, **kwargs):
        queue_entry = self.get_object()
        area_id = request.data.get("area")
        if not area_id:
            raise ValidationError({"area": "This field is required."})
        area = get_object_or_404(Area, pk=area_id)

        change_area(queue_entry, area)

        serializer = self.get_serializer(queue_entry)
        return Response(serializer.data)


class QueueEntryFullEditView(RetrieveUpdateAPIView):
    authentication_classes = [CookieJWTAuthentication]
    permission_classes = [IsAdminUser | IsOperator]
    queryset = QueueEntry.objects.all()
    serializer_class = QueueEntryFullEditSerializer
    lookup_url_kwarg = "queue_entry_id"


class QueueEntryAwaitingNFListView(ListAPIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    filter_backends = []
    pagination_class = None
    serializer_class = QueueEntryAwaitingNFSerializer

    def get_queryset(self):
        return (
            QueueEntry.objects.filter(status=QueueEntry.Status.AWAITING_CONCLUSION)
            .select_related("area")
            .order_by("awaiting_conclusion_time")
        )


class QueueEntryExportView(GenericAPIView):
    authentication_classes = [CookieJWTAuthentication]
    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend, SearchFilter, OrderingFilter]
    filterset_class = QueueEntryFilter
    ordering_fields = ["created_at", "start_time", "end_time", "queue_order"]
    search_fields = ["truck_plate", "truck_driver", "truck_cpf", "company_name"]

    def get_queryset(self):
        user = self.request.user
        queryset = QueueEntry.objects.select_related("area")

        if user.is_superuser or user.role in (
            User.Role.ADMIN,
            User.Role.OPERATOR,
            User.Role.VIEWER,
        ):
            return queryset

        if user.role == User.Role.COMPANY and user.company:
            return queryset.filter(company_name=user.company.name)

        return queryset.none()

    def get(self, request, *args, **kwargs):
        entries = self.filter_queryset(self.get_queryset())
        content = build_queue_entries_workbook(entries)

        response = HttpResponse(
            content,
            content_type=(
                "application/vnd.openxmlformats-officedocument" ".spreadsheetml.sheet"
            ),
        )
        response["Content-Disposition"] = (
            'attachment; filename="historico-agendamentos.xlsx"'
        )
        return response
