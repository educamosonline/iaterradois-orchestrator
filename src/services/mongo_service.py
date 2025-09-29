import asyncio
from typing import Dict, List, Optional, Any
from motor.motor_asyncio import AsyncIOMotorClient
from pymongo.errors import OperationFailure, DuplicateKeyError
import pymongo

from src.config import settings
from src.logging_config import get_logger

logger = get_logger(__name__)


class MongoService:
    """Service for MongoDB operations and migrations"""

    def __init__(self, uri: Optional[str] = None):
        self.uri = uri or settings.mongodb_uri
        self.client = None
        self.db = None

    async def connect(self, database: str = "terra") -> bool:
        """Connect to MongoDB"""
        if not self.uri:
            logger.warning("MongoDB URI not configured, skipping connection")
            return False

        try:
            self.client = AsyncIOMotorClient(self.uri)
            self.db = self.client[database]

            # Test connection
            await self.client.admin.command('ping')
            logger.info(f"Connected to MongoDB: {database}")
            return True

        except Exception as e:
            logger.error(f"Failed to connect to MongoDB: {e}")
            return False

    async def disconnect(self):
        """Disconnect from MongoDB"""
        if self.client:
            self.client.close()
            logger.info("Disconnected from MongoDB")

    async def create_indexes(self, database: str = "terra") -> Dict[str, Any]:
        """
        Create indexes for TerraDois collections

        Args:
            database: Database name

        Returns:
            Results of index creation
        """
        if not await self.connect(database):
            return {"success": False, "error": "Failed to connect to MongoDB"}

        results = {
            "success": True,
            "indexes_created": [],
            "errors": [],
        }

        try:
            # Messages collection indexes
            messages_collection = self.db.messages

            # Index definitions for messages
            message_indexes = [
                # Primary query patterns
                {
                    "keys": [("conversation_id", 1), ("agent_id", 1), ("created_at", -1)],
                    "name": "conversation_agent_created",
                    "background": True,
                },
                # Active messages lookup
                {
                    "keys": [("active", 1), ("created_at", -1)],
                    "name": "active_created",
                    "background": True,
                },
                # Agent-specific queries
                {
                    "keys": [("agent_id", 1), ("created_at", -1)],
                    "name": "agent_created",
                    "background": True,
                },
                # Conversation lookup
                {
                    "keys": [("conversation_id", 1), ("created_at", -1)],
                    "name": "conversation_created",
                    "background": True,
                },
                # Message type filtering
                {
                    "keys": [("message_type", 1), ("created_at", -1)],
                    "name": "type_created",
                    "background": True,
                },
                # TTL index for automatic cleanup
                {
                    "keys": [("expires_at", 1)],
                    "name": "ttl_expires",
                    "expireAfterSeconds": 0,
                    "background": True,
                },
            ]

            # Create indexes for messages
            for index_spec in message_indexes:
                try:
                    keys = index_spec.pop("keys")
                    index_name = await messages_collection.create_index(keys, **index_spec)
                    results["indexes_created"].append({
                        "collection": "messages",
                        "index": index_name,
                        "keys": keys,
                    })
                    logger.info(f"Created index {index_name} on messages collection")

                except DuplicateKeyError:
                    logger.debug(f"Index {index_spec.get('name', 'unnamed')} already exists on messages")
                except Exception as e:
                    error_msg = f"Failed to create index on messages: {e}"
                    logger.error(error_msg)
                    results["errors"].append(error_msg)

            # Conversations collection indexes
            conversations_collection = self.db.conversations

            conversation_indexes = [
                {
                    "keys": [("user_id", 1), ("created_at", -1)],
                    "name": "user_created",
                    "background": True,
                },
                {
                    "keys": [("agent_id", 1), ("created_at", -1)],
                    "name": "agent_created_conv",
                    "background": True,
                },
                {
                    "keys": [("status", 1), ("updated_at", -1)],
                    "name": "status_updated",
                    "background": True,
                },
            ]

            # Create indexes for conversations
            for index_spec in conversation_indexes:
                try:
                    keys = index_spec.pop("keys")
                    index_name = await conversations_collection.create_index(keys, **index_spec)
                    results["indexes_created"].append({
                        "collection": "conversations",
                        "index": index_name,
                        "keys": keys,
                    })
                    logger.info(f"Created index {index_name} on conversations collection")

                except DuplicateKeyError:
                    logger.debug(f"Index {index_spec.get('name', 'unnamed')} already exists on conversations")
                except Exception as e:
                    error_msg = f"Failed to create index on conversations: {e}"
                    logger.error(error_msg)
                    results["errors"].append(error_msg)

            # Agents collection indexes
            agents_collection = self.db.agents

            agent_indexes = [
                {
                    "keys": [("name", 1)],
                    "name": "agent_name",
                    "unique": True,
                    "background": True,
                },
                {
                    "keys": [("active", 1), ("created_at", -1)],
                    "name": "active_created_agents",
                    "background": True,
                },
            ]

            # Create indexes for agents
            for index_spec in agent_indexes:
                try:
                    keys = index_spec.pop("keys")
                    index_name = await agents_collection.create_index(keys, **index_spec)
                    results["indexes_created"].append({
                        "collection": "agents",
                        "index": index_name,
                        "keys": keys,
                    })
                    logger.info(f"Created index {index_name} on agents collection")

                except DuplicateKeyError:
                    logger.debug(f"Index {index_spec.get('name', 'unnamed')} already exists on agents")
                except Exception as e:
                    error_msg = f"Failed to create index on agents: {e}"
                    logger.error(error_msg)
                    results["errors"].append(error_msg)

            logger.info(f"Index creation completed: {len(results['indexes_created'])} created, {len(results['errors'])} errors")

        except Exception as e:
            error_msg = f"Failed to create indexes: {e}"
            logger.error(error_msg)
            results["success"] = False
            results["errors"].append(error_msg)

        finally:
            await self.disconnect()

        return results

    async def setup_ttl(self, database: str = "terra", ttl_days: int = 30) -> Dict[str, Any]:
        """
        Setup TTL (Time To Live) for automatic document cleanup

        Args:
            database: Database name
            ttl_days: TTL in days

        Returns:
            Results of TTL setup
        """
        if not await self.connect(database):
            return {"success": False, "error": "Failed to connect to MongoDB"}

        results = {
            "success": True,
            "ttl_configured": [],
            "errors": [],
        }

        try:
            # Configure TTL for messages collection
            messages_collection = self.db.messages

            # Ensure expires_at field exists and has appropriate values
            bulk_ops = []

            # Find documents without expires_at
            cursor = messages_collection.find({"expires_at": {"$exists": False}})
            count = 0

            async for doc in cursor:
                from datetime import datetime, timedelta
                expires_at = doc.get("created_at", datetime.utcnow()) + timedelta(days=ttl_days)

                bulk_ops.append(
                    pymongo.UpdateOne(
                        {"_id": doc["_id"]},
                        {"$set": {"expires_at": expires_at}}
                    )
                )
                count += 1

                # Execute in batches
                if len(bulk_ops) >= 1000:
                    await messages_collection.bulk_write(bulk_ops)
                    bulk_ops = []

            # Execute remaining operations
            if bulk_ops:
                await messages_collection.bulk_write(bulk_ops)

            if count > 0:
                results["ttl_configured"].append({
                    "collection": "messages",
                    "documents_updated": count,
                    "ttl_days": ttl_days,
                })
                logger.info(f"Updated {count} messages with expires_at field")

            # Verify TTL index exists
            indexes = await messages_collection.list_indexes().to_list(length=None)
            ttl_index_exists = any(
                idx.get("expireAfterSeconds") == 0
                for idx in indexes
                if "expires_at" in str(idx.get("key", {}))
            )

            if not ttl_index_exists:
                # Create TTL index
                await messages_collection.create_index(
                    "expires_at",
                    expireAfterSeconds=0,
                    background=True,
                    name="ttl_expires"
                )
                logger.info("Created TTL index for messages collection")

            logger.info(f"TTL setup completed for {ttl_days} days retention")

        except Exception as e:
            error_msg = f"Failed to setup TTL: {e}"
            logger.error(error_msg)
            results["success"] = False
            results["errors"].append(error_msg)

        finally:
            await self.disconnect()

        return results

    async def get_collection_stats(self, database: str = "terra") -> Dict[str, Any]:
        """Get statistics for collections"""
        if not await self.connect(database):
            return {"success": False, "error": "Failed to connect to MongoDB"}

        try:
            collections = await self.db.list_collection_names()
            stats = {}

            for collection_name in collections:
                try:
                    collection = self.db[collection_name]

                    # Get basic stats
                    count = await collection.count_documents({})

                    # Get collection stats from MongoDB
                    coll_stats = await self.db.command("collStats", collection_name)

                    stats[collection_name] = {
                        "document_count": count,
                        "size_bytes": coll_stats.get("size", 0),
                        "avg_obj_size": coll_stats.get("avgObjSize", 0),
                        "index_count": coll_stats.get("nindexes", 0),
                        "total_index_size": coll_stats.get("totalIndexSize", 0),
                    }

                except Exception as e:
                    logger.error(f"Failed to get stats for collection {collection_name}: {e}")
                    stats[collection_name] = {"error": str(e)}

            await self.disconnect()
            return {"success": True, "stats": stats}

        except Exception as e:
            logger.error(f"Failed to get collection stats: {e}")
            await self.disconnect()
            return {"success": False, "error": str(e)}

    async def cleanup_expired_documents(self, database: str = "terra") -> Dict[str, Any]:
        """
        Manual cleanup of expired documents (TTL backup)

        Args:
            database: Database name

        Returns:
            Cleanup results
        """
        if not await self.connect(database):
            return {"success": False, "error": "Failed to connect to MongoDB"}

        results = {
            "success": True,
            "collections_cleaned": [],
            "total_deleted": 0,
            "errors": [],
        }

        try:
            from datetime import datetime

            # Clean messages collection
            messages_collection = self.db.messages

            # Delete expired messages
            delete_result = await messages_collection.delete_many({
                "expires_at": {"$lt": datetime.utcnow()}
            })

            if delete_result.deleted_count > 0:
                results["collections_cleaned"].append({
                    "collection": "messages",
                    "deleted_count": delete_result.deleted_count,
                })
                results["total_deleted"] += delete_result.deleted_count
                logger.info(f"Deleted {delete_result.deleted_count} expired messages")

            # Clean old conversations (optional)
            # conversations_collection = self.db.conversations
            # ... additional cleanup logic

            logger.info(f"Cleanup completed: {results['total_deleted']} documents deleted")

        except Exception as e:
            error_msg = f"Failed to cleanup expired documents: {e}"
            logger.error(error_msg)
            results["success"] = False
            results["errors"].append(error_msg)

        finally:
            await self.disconnect()

        return results

    async def validate_database_connection(self) -> Dict[str, Any]:
        """Validate MongoDB connection and permissions"""
        if not self.uri:
            return {
                "success": False,
                "error": "MongoDB URI not configured",
            }

        try:
            client = AsyncIOMotorClient(self.uri)

            # Test basic connection
            await client.admin.command('ping')

            # Test database access
            db = client.get_default_database() or client["terra"]
            collections = await db.list_collection_names()

            # Test write permissions
            test_collection = db["_orchestrator_test"]
            await test_collection.insert_one({"test": True, "timestamp": datetime.utcnow()})
            await test_collection.delete_many({"test": True})

            client.close()

            return {
                "success": True,
                "message": "MongoDB connection validated",
                "database": db.name,
                "collections_count": len(collections),
                "collections": collections,
            }

        except Exception as e:
            logger.error(f"MongoDB validation failed: {e}")
            return {
                "success": False,
                "error": str(e),
            }