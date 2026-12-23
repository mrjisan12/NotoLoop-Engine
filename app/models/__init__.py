"""Import every model so migrations discover the complete database schema."""

from app.models.blog import BlogPost
from app.models.chatbot import ChatbotFaq
from app.models.contact import ContactRequest
from app.models.notification import Notification
from app.models.profile import UserProfile
from app.models.promo import PromoPopup
from app.models.rbac import Permission, Role, role_permissions
from app.models.referral import ReferralCode
from app.models.setup import DocumentType, Institution, StudyLevel, Subject
from app.models.store import (
    PaymentTransaction,
    ResourceDocType,
    ResourcePurchase,
    ResourceStatus,
    StoreFollow,
    StoreMessage,
    StoreResource,
    StoreReview,
    WithdrawalRequest,
    WithdrawalStatus,
)
from app.models.suggestion import Suggestion
from app.models.user import RefreshToken, User, UserStatus, user_roles
from app.models.verification import EmailVerification, VerificationPurpose

__all__ = [
    "BlogPost",
    "ChatbotFaq",
    "ContactRequest",
    "DocumentType",
    "EmailVerification",
    "Institution",
    "Notification",
    "Permission",
    "PromoPopup",
    "ReferralCode",
    "RefreshToken",
    "ResourceDocType",
    "ResourcePurchase",
    "ResourceStatus",
    "Role",
    "StoreFollow",
    "StoreMessage",
    "StoreResource",
    "StoreReview",
    "StudyLevel",
    "Subject",
    "Suggestion",
    "User",
    "UserProfile",
    "UserStatus",
    "VerificationPurpose",
    "WithdrawalRequest",
    "WithdrawalStatus",
    "role_permissions",
    "user_roles",
]
