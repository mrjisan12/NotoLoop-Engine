from app.core.config import settings
from app.services.storage import delete_image, store_image


async def store_profile_photo(storage, upload, user_id):
    return await store_image(
        storage,
        upload,
        "profile_photo",
        max_bytes=settings.PROFILE_PHOTO_MAX_BYTES,
        label="Profile photo",
        owner_id=user_id,
    )


async def delete_profile_photo(storage, key, user_id):
    await delete_image(storage, key, "profile_photo", owner_id=user_id)


async def store_store_banner(storage, upload, user_id):
    return await store_image(
        storage,
        upload,
        "store_banner",
        max_bytes=settings.PROFILE_PHOTO_MAX_BYTES,
        label="Store banner",
        owner_id=user_id,
    )


async def delete_store_banner(storage, key, user_id):
    await delete_image(storage, key, "store_banner", owner_id=user_id)
