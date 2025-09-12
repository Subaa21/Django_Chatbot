
from django.urls import path
from . import views

urlpatterns = [
    # Authentication URLs
    path('', views.index_view, name='index'),  # Main chatbot interface
    path('login/', views.login_view, name='login'),
    path('signup/', views.signup_view, name='signup'),
    path('logout/', views.logout_view, name='logout'),
    path('forgot-password/', views.forgot_password_view, name='forgot_password'),
    
    # Chat functionality URLs
    path('chatbot/', views.chatbot_view, name='chatbot'),  # Legacy redirect
    path('send_message/', views.send_message, name='send_message'),
    path('new_chat/', views.new_chat_session, name='new_chat'),
    path('delete_session/<str:session_id>/', views.delete_chat_session, name='delete_session'),
    path('rename_session/<str:session_id>/', views.rename_chat_session, name='rename_session'),
]
