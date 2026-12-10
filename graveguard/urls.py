from django.urls import path
from django.conf import settings
from django.conf.urls.static import static
from . import views

urlpatterns = [
    path("", views.home, name="home"),
    path("how-it-works/", views.how_it_works, name="how-it-works"),
    path("about-the-project/", views.about_the_project, name="about-the-project"),
    path("about-us/", views.about_us, name="about-us"),
    path('download/', views.download, name='download'),
    path('download/apk/', views.download_apk, name='download-apk'),


    path("admin-login/", views.admin_login, name="admin-login"),
    path("admin-homepage/", views.admin_homepage, name="admin-homepage"),
    path("admin-analytics/", views.admin_analytics, name="admin-analytics"),
    path("admin-payments/", views.admin_payments, name="admin-payments"),
    path("admin-payments/export/", views.admin_payments_export, name="admin-payments-export"),

    path("admin-vacancy/", views.admin_vacancy, name="admin-vacancy"),
    path("admin-vacancy/export/", views.admin_vacancy_export, name="admin-vacancy-export"),


    path("admin-admins/", views.admin_admins, name="admin-admins"),
    path("admin-admins/<int:admin_id>/delete/", views.admin_delete_admin, name="admin-delete-admin"),
    path("admin-logs/", views.admin_logs, name="admin-logs"),

    path("admin-graves/", views.admin_graves, name="admin-graves"),
    path("admin-graves/<int:record_id>/delete/", views.admin_grave_delete, name="admin-grave-delete"),
    path("admin-graves/<int:record_id>/update/", views.admin_grave_update, name="admin-grave-update"),
    path("admin-graves/<int:record_id>/inspection/", views.admin_grave_inspection, name="admin-grave-inspection"),

    path("admin-logout/", views.admin_logout, name="admin-logout"), 


    path("api/memorials/", views.memorial_list),
    path("api/memorials/version/", views.memorials_version),


    path("api/memorials/search/", views.memorial_search),
    path("api/registration/", views.submit_registration),
    path("api/registration/<str:reference_no>/", views.registration_status), 
    path("api/login/", views.login_user),
]

if settings.DEBUG:
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)