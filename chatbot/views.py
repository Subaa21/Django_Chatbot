import requests
import json
import logging
import base64

from django.conf import settings
from django.shortcuts import render, redirect, get_object_or_404
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from django.contrib.auth.models import User
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordResetForm
from django.core.mail import send_mail
from .models import ChatMessage, ChatSession

# Set up logging
logger = logging.getLogger(__name__)


def signup_view(request):
    """User registration view"""
    if request.user.is_authenticated:
        return redirect('index')
        
    if request.method == 'POST':
        username = request.POST.get('username', '').strip()
        password = request.POST.get('password', '').strip()
        confirm_password = request.POST.get('confirm_password', '').strip()
        email = request.POST.get('email', '').strip()

        # Server-side validations
        if not username or not password or not confirm_password:
            messages.error(request, "All fields are required.")
            return render(request, 'chatbot/signup.html')

        if len(password) < 6:
            messages.error(request, "Password must be at least 6 characters.")
            return render(request, 'chatbot/signup.html')

        if password != confirm_password:
            messages.error(request, "Passwords do not match.")
            return render(request, 'chatbot/signup.html')

        if User.objects.filter(username=username).exists():
            messages.error(request, "Username already exists.")
            return render(request, 'chatbot/signup.html')

        if email and User.objects.filter(email=email).exists():
            messages.error(request, "Email already registered.")
            return render(request, 'chatbot/signup.html')

        try:
            user = User.objects.create_user(username=username, password=password, email=email)
            messages.success(request, "Account created successfully! Please login.")
            return redirect('login')
        except Exception as e:
            messages.error(request, "Error creating account. Please try again.")
            return render(request, 'chatbot/signup.html')

    return render(request, 'chatbot/signup.html')


def login_view(request):
    """User login view"""
    if request.user.is_authenticated:
        return redirect('index')
        
    if request.method == 'POST':
        username = request.POST.get('username', '').strip()
        password = request.POST.get('password', '').strip()

        if not username or not password:
            messages.error(request, "Both username and password are required.")
            return render(request, 'chatbot/login.html')

        user = authenticate(request, username=username, password=password)
        if user:
            login(request, user)
            # Redirect to the page they were trying to access, or default to index
            next_url = request.GET.get('next', 'index')
            return redirect(next_url)
        else:
            messages.error(request, "Invalid username or password.")

    return render(request, 'chatbot/login.html')


@login_required
def logout_view(request):
    """User logout view"""
    logout(request)
    messages.success(request, "You have been logged out successfully.")
    return redirect('login')


@login_required
def index_view(request):
    """Main chatbot interface - shows chat sessions and current chat"""
    # Get user's chat sessions
    chat_sessions = ChatSession.objects.filter(user=request.user)
    
    # Get current session from URL parameter or create/get the latest one
    session_id = request.GET.get('session_id')
    current_session = None
    chat_messages = []
    
    if session_id:
        try:
            current_session = get_object_or_404(ChatSession, id=session_id, user=request.user)
            chat_messages = current_session.messages.all()
        except:
            # If session doesn't exist or doesn't belong to user, create new one
            current_session = ChatSession.objects.create(user=request.user, title="New Chat")
    else:
        # Get the most recent session or create a new one
        current_session = chat_sessions.first()
        if not current_session:
            current_session = ChatSession.objects.create(user=request.user, title="New Chat")
        chat_messages = current_session.messages.all()
    
    context = {
        'chat_sessions': chat_sessions,
        'current_session': current_session,
        'chat_messages': chat_messages,
        'user': request.user,
    }
    
    return render(request, 'chatbot/index.html', context)


@login_required
def new_chat_session(request):
    """Create a new chat session"""
    new_session = ChatSession.objects.create(user=request.user, title="New Chat")
    return redirect(f'/?session_id={new_session.id}')


@login_required
def delete_chat_session(request, session_id):
    """Delete a chat session"""
    if request.method == 'POST':
        try:
            session = get_object_or_404(ChatSession, id=session_id, user=request.user)
            session.delete()
            messages.success(request, "Chat session deleted successfully.")
        except Exception as e:
            messages.error(request, "Error deleting chat session.")
    
    return redirect('index')


@login_required
def rename_chat_session(request, session_id):
    """Rename a chat session"""
    if request.method == 'POST':
        try:
            session = get_object_or_404(ChatSession, id=session_id, user=request.user)
            new_title = request.POST.get('title', '').strip()
            if new_title:
                session.title = new_title
                session.save()
                return JsonResponse({'success': True, 'title': new_title})
            else:
                return JsonResponse({'success': False, 'error': 'Title cannot be empty'})
        except Exception as e:
            return JsonResponse({'success': False, 'error': str(e)})
    
    return JsonResponse({'success': False, 'error': 'Invalid request method'})


def chatbot_view(request):
    """Legacy redirect to main index"""
    return redirect('index')


@csrf_exempt
@require_POST
@login_required
def send_message(request):
    """Handle sending messages to Gemini and returning responses with full conversation context"""
    try:
        logger.info("Incoming content-type: %s", request.content_type)

        user_message, doc_file, file_uri = "", None, None
        session_id = None

        # Case 1: multipart/form-data (file upload or fileUri from frontend)
        if request.content_type and request.content_type.startswith("multipart/form-data"):
            user_message = request.POST.get("message", "").strip()
            doc_file = request.FILES.get("fileInput")
            file_uri = request.POST.get("fileUri")
            session_id = request.POST.get("session_id")

        # Case 2: JSON body
        else:
            try:
                raw_body = request.body.decode("utf-8")
                logger.debug("Raw JSON body: %s", raw_body)
                data = json.loads(raw_body)
            except Exception:
                return JsonResponse({"error": "Invalid JSON"}, status=400)

            user_message = data.get("message", "").strip()
            file_uri = data.get("fileUri")
            session_id = data.get("session_id")
            doc_file = None

        logger.info("User Message: %s", user_message)
        logger.info("Session ID: %s", session_id)

        if not user_message and not doc_file and not file_uri:
            return JsonResponse({"error": "Message or document required"}, status=400)

        if not getattr(settings, "GEMINI_API_KEY", None):
            return JsonResponse({"error": "Gemini API key not configured"}, status=500)

        # Get or create chat session
        if session_id:
            try:
                chat_session = get_object_or_404(ChatSession, id=session_id, user=request.user)
            except:
                chat_session = ChatSession.objects.create(user=request.user, title="New Chat")
        else:
            chat_session = ChatSession.objects.create(user=request.user, title="New Chat")

        # Get conversation history for context
        previous_messages = chat_session.messages.all()
        
        # Build input parts with conversation history
        parts = []

        # Add conversation context if there are previous messages
        if previous_messages.exists():
            context_text = "Previous conversation:\n"
            for msg in previous_messages:
                context_text += f"User: {msg.user_message}\n"
                context_text += f"Assistant: {msg.bot_response}\n\n"
            context_text += f"Current user message: {user_message}"
            
            parts.append({
                "text": f"You are a helpful assistant. Here's our conversation so far:\n\n{context_text}\n\nPlease respond to the current user message while keeping the conversation context in mind."
            })
        else:
            # First message in the session
            if user_message:
                # Auto-generate session title from first message
                title_words = user_message.split()[:4]
                if title_words:
                    chat_session.title = " ".join(title_words) + "..."
                    chat_session.save()
            
            parts.append({
                "text": f"You are a helpful assistant. Please respond to: {user_message}"
            })

        # Handle uploaded file
        if doc_file:
            try:
                doc_bytes = doc_file.read()
                doc_b64 = base64.b64encode(doc_bytes).decode("utf-8")

                parts.append({
                    "inline_data": {
                        "mime_type": doc_file.content_type,
                        "data": doc_b64
                    }
                })
                logger.info("Attached document: %s (%s)", doc_file.name, doc_file.content_type)
            except Exception as doc_err:
                logger.error("Document processing failed: %s", str(doc_err))
                return JsonResponse({"error": "Invalid document file"}, status=400)

        # Handle Gemini-hosted file (already uploaded via /upload API)
        if file_uri:
            # default to PDF if unknown
            mime_type = "application/pdf"
            if file_uri.lower().endswith(".txt"):
                mime_type = "text/plain"
            elif file_uri.lower().endswith(".docx"):
                mime_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

            parts.append({
                "file_data": {
                    "file_uri": file_uri,
                    "mime_type": mime_type
                }
            })
            logger.info("Attached Gemini file reference: %s", file_uri)

        # Build payload (must include role)
        payload = {
            "contents": [
                {
                    "role": "user",
                    "parts": parts
                }
            ],
            "generationConfig": {
                "temperature": 0.7,
                "maxOutputTokens": 800,
                "topP": 0.8,
                "topK": 10,
            },
        }

        url = (
            f"https://generativelanguage.googleapis.com/v1beta/"
            f"models/gemini-1.5-flash:generateContent?key={settings.GEMINI_API_KEY}"
        )
        headers = {"Content-Type": "application/json"}

        logger.info("Sending request to Gemini...")
        r = requests.post(url, headers=headers, json=payload, timeout=60)

        if r.status_code == 200:
            resp_data = r.json()
            logger.debug("Gemini response: %s", resp_data)

            candidates = resp_data.get("candidates", [])
            if candidates:
                parts_out = candidates[0].get("content", {}).get("parts", [])
                bot_response = parts_out[0].get("text", "") if parts_out else ""

                # Save the message to database with proper session and user association
                try:
                    chat_message = ChatMessage.objects.create(
                        session=chat_session,
                        user=request.user,
                        user_message=user_message or "[Document uploaded]",
                        bot_response=bot_response,
                    )
                    
                    # Update session timestamp
                    chat_session.save()
                    
                    return JsonResponse({
                        "response": bot_response, 
                        "success": True,
                        "session_id": str(chat_session.id),
                        "message_id": chat_message.id
                    })
                except Exception as db_err:
                    logger.warning("DB save failed: %s", str(db_err))
                    return JsonResponse({"response": bot_response, "success": True})

            return JsonResponse({"error": "No response from Gemini"}, status=500)

        else:
            err = r.json() if r.content else {}
            msg = err.get("error", {}).get("message", "Unknown error")
            logger.error("Gemini API Error %s: %s", r.status_code, msg)
            return JsonResponse({"error": msg}, status=r.status_code)

    except Exception as e:
        logger.exception("Unexpected error in send_message")
        return JsonResponse({"error": f"Unexpected error: {str(e)}"}, status=500)


def forgot_password_view(request):
    """Password reset view"""
    if request.method == 'POST':
        email = request.POST.get('email', '').strip()
        if email:
            form = PasswordResetForm({'email': email})
            if form.is_valid():
                form.save(
                    request=request,
                    use_https=False,
                    from_email=getattr(settings, 'DEFAULT_FROM_EMAIL', None),
                    email_template_name='chatbot/password_reset_email.html'
                )
                messages.success(request, "Password reset email sent.")
                return redirect('login')
            else:
                messages.error(request, "Invalid email address.")
        else:
            messages.error(request, "Email is required.")
    
    return render(request, 'chatbot/forgot_password.html')