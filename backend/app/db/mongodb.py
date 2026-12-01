from motor.motor_asyncio import AsyncIOMotorClient
import logging
import os
from app.core.config import settings
from pymongo import ASCENDING, DESCENDING

logger = logging.getLogger("uvicorn.error")

class Database:
    client: AsyncIOMotorClient = None

db = Database()

async def connect_to_mongo():
    try:
        if settings.MONGODB_URI.startswith("mongodb+srv://"):
            logger.info("MongoDB Atlas configured")
        elif settings.MONGODB_URI.startswith("mongodb://"):
            logger.info("Local MongoDB configured")
        else:
            logger.warning("Unknown MongoDB URI scheme configured")

        if os.getenv("TESTING") == "1":
            logger.info("Using mongomock_motor for testing")
            from mongomock_motor import AsyncMongoMockClient
            db.client = AsyncMongoMockClient()
        else:
            logger.info(f"Connecting to MongoDB instance. DB Name: {settings.MONGODB_DB_NAME}")
            db.client = AsyncIOMotorClient(
                settings.MONGODB_URI,
                serverSelectionTimeoutMS=5000,
                connectTimeoutMS=5000,
                socketTimeoutMS=15000,
                maxPoolSize=50,
                minPoolSize=5,
            )
            await db.client.admin.command('ping')
            logger.info("MongoDB ping successful.")

        database = db.client[settings.MONGODB_DB_NAME]

        # Core user & profile indexes
        await database.users.create_index([("email", ASCENDING)], unique=True)
        await database.profiles.create_index([("user_id", ASCENDING)], unique=True)
        await database.refresh_tokens.create_index([("jti", ASCENDING)], unique=True)
        await database.refresh_tokens.create_index([("user_id", ASCENDING)])
        await database.refresh_tokens.create_index([("expires_at", ASCENDING)], expireAfterSeconds=0)

        # Nutrition indexes
        await database.meals.create_index([("user_id", ASCENDING)])
        await database.meals.create_index([("user_id", ASCENDING), ("consumed_at", ASCENDING)])
        await database.saved_meals.create_index([("user_id", ASCENDING), ("created_at", DESCENDING)])

        # Plans indexes
        await database.meal_plans.create_index([("user_id", ASCENDING), ("date", ASCENDING)])
        await database.workout_plans.create_index([("user_id", ASCENDING), ("date", ASCENDING)])
        await database.fitness_plans.create_index([("user_id", ASCENDING), ("created_at", DESCENDING)])

        # AI & Tracking indexes
        await database.ai_conversations.create_index([("user_id", ASCENDING), ("updated_at", DESCENDING)])
        await database.workouts.create_index([("user_id", ASCENDING)])
        await database.workouts.create_index([("user_id", ASCENDING), ("started_at", DESCENDING)])
        await database.goals.create_index([("user_id", ASCENDING)])
        await database.measurements.create_index([("user_id", ASCENDING), ("date", DESCENDING)])
        await database.achievements.create_index([("user_id", ASCENDING), ("key", ASCENDING)])

        logger.info("Indexes verified/created successfully.")
    except Exception as e:
        logger.error(f"Error connecting to MongoDB or creating indexes: {e}")
        raise

    logger.info("MongoDB initialization complete.")

async def close_mongo_connection():
    logger.info("Closing MongoDB connection...")
    if db.client and hasattr(db.client, "close"):
        db.client.close()
    logger.info("MongoDB connection closed")

def get_database():
    return db.client[settings.MONGODB_DB_NAME]
