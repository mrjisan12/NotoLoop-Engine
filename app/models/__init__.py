"""Import every model so migrations discover the complete database schema."""

from app.models.profile import UserProfile
from app.models.rbac import Permission, Role, role_permissions
from app.models.setup import StudyLevel, Subject, University
from app.models.user import User, UserStatus, user_roles
from app.models.verification import EmailVerification, VerificationPurpose

__all__ = [
    "EmailVerification",
    "Permission",
    "Role",
    "StudyLevel",
    "Subject",
    "University",
    "User",
    "UserProfile",
    "UserStatus",
    "VerificationPurpose",
    "role_permissions",
    "user_roles",
]
