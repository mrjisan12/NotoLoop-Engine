"""Import every model so migrations discover the complete database schema."""

from app.models.profile import UserProfile
from app.models.rbac import Permission, Role, role_permissions
from app.models.setup import Institution, StudyLevel, Subject
from app.models.user import User, UserStatus, user_roles
from app.models.verification import EmailVerification, VerificationPurpose

__all__ = [
    "EmailVerification",
    "Institution",
    "Permission",
    "Role",
    "StudyLevel",
    "Subject",
    "User",
    "UserProfile",
    "UserStatus",
    "VerificationPurpose",
    "role_permissions",
    "user_roles",
]
