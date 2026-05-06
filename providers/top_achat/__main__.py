import asyncio
import logging
import pprint

import click
import httpx
import redis.asyncio as aioredis
from bson.objectid import ObjectId
from motor.motor_asyncio import AsyncIOMotorClient, AsyncIOMotorCollection

from . import fetch_price, fetch_product_page
from .exceptions import JobFailure

REDIS_URI = "127.0.0.1"
MONGO_URI = "mongodb://127.0.0.1"

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("top_achat")


async def save_to_object(
    _id: str,
    fieldname: str,
    field_value: str,
    collection: AsyncIOMotorCollection,
) -> None:
    await collection.update_one(
        {"_id": ObjectId(_id)},
        {
            "$set": {
                fieldname: field_value,
            }
        },
    )


@click.group()
def cli():
    pass


@click.command()
@click.argument(
    "channel",
    default="processor",
)
@click.argument(
    "collection_name",
    default="cpu",
)
@click.argument(
    "mongo_db_name",
    default="providers",
)
@click.option("--redis-url", help="The url to connect to redis")
@click.option("--mongo-url", help="The url to connect to mongo")
def page(
    channel: str,
    collection_name: str,
    mongo_db_name: str,
    redis_url: str | None = None,
    mongo_url: str | None = None,
) -> None:
    asyncio.run(_page(channel, collection_name, mongo_db_name, redis_url, mongo_url))


async def _page(
    channel: str,
    collection_name: str,
    mongo_db_name: str,
    redis_url: str | None = None,
    mongo_url: str | None = None,
) -> None:
    redis_client = aioredis.Redis(host=redis_url or REDIS_URI)
    mongo_client = AsyncIOMotorClient(mongo_url or MONGO_URI)
    pubsub_client = redis_client.pubsub()

    db = mongo_client[mongo_db_name]
    collection = db[collection_name]

    await pubsub_client.subscribe(channel)

    logger.info(f"Successfully subscribed to {channel}, waiting for message")

    async with httpx.AsyncClient() as http_client:
        async for message in pubsub_client.listen():
            if message["type"] != "message":
                continue

            data = message.get("data")
            if not data:
                continue

            _id, name = data.decode("utf-8").split(";")

            logger.info(f"Received message with {_id=}, processing ...")

            try:
                product_page = await fetch_product_page(name, http_client)
            except JobFailure as e:
                logger.exception("Could not process the message", exc_info=e)
                continue

            await save_to_object(_id, "top_achat", product_page, collection)

            logger.info("Saved page to object")


@click.command()
@click.argument(
    "object_id",
)
@click.argument(
    "collection_name",
    default="cpu",
)
@click.argument(
    "mongo_db_name",
    default="providers",
)
@click.option("--mongo-url", help="The url to connect to mongo")
def price(
    object_id: str,
    collection_name: str,
    mongo_db_name: str,
    mongo_url: str | None = None,
) -> None:
    asyncio.run(_price(object_id, collection_name, mongo_db_name, mongo_url))


async def _price(
    object_id: str,
    collection_name: str,
    mongo_db_name: str,
    mongo_url: str | None = None,
) -> None:
    mongo_client = AsyncIOMotorClient(mongo_url or MONGO_URI)

    db = mongo_client[mongo_db_name]
    collection = db[collection_name]

    obj = await collection.find_one(
        {"_id": ObjectId(object_id)},
    )

    logger.info(f"{object_id=} successfully loaded")

    url: str | None = obj.get("top_achat")

    if url is None:
        raise ValueError(f"Couldn't find any top_achat url on {object_id=}")

    logger.info("Fetching price")

    async with httpx.AsyncClient() as http_client:
        try:
            fetched_price = await fetch_price(url, http_client)
        except JobFailure as e:
            logger.exception(
                f"Couldn't fetch the price for {object_id=}", exc_info=e)
            return

    logger.info("Saving price")

    await save_to_object(object_id, "top_achat_price", fetched_price, collection)

    logger.info(f"Price ({fetched_price} €) saved")


@click.command()
@click.argument(
    "collection_name",
    default="cpu",
)
@click.argument(
    "mongo_db_name",
    default="providers",
)
@click.option("--mongo-url", help="The url to connect to mongo")
@click.option("-n")
def first(
    collection_name: str,
    mongo_db_name: str,
    mongo_url: str | None = None,
    n: str | int = 1,
):
    asyncio.run(_first(collection_name, mongo_db_name, mongo_url, n))


async def _first(
    collection_name: str,
    mongo_db_name: str,
    mongo_url: str | None = None,
    n: str | int = 1,
):
    mongo_client = AsyncIOMotorClient(mongo_url or MONGO_URI)
    db = mongo_client[mongo_db_name]
    collection = db[collection_name]

    obj = None
    async for obj in collection.find().limit(int(n)):
        pass

    pprint.pprint(obj)


cli.add_command(page)
cli.add_command(price)
cli.add_command(first)


if __name__ == "__main__":
    cli()
