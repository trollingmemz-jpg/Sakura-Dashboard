"""Loopback MP3 origin for Sakura Connect."""
import asyncio
import logging
import os
import re
import time
from contextlib import suppress
from urllib.parse import urlsplit

from signing import STREAM_PATH, signature

LOG = logging.getLogger("sakura-connect")
MAX_CONNECTIONS = 16
CLIENT_QUEUE = 12
SOURCE = os.getenv("SAKURA_SOURCE", "sakura_bridge.monitor")


async def capture(listeners):
    while True:
        recorder = encoder = None
        read_fd, write_fd = os.pipe()
        try:
            try:
                recorder = await asyncio.create_subprocess_exec(
                    "pw-record", "--target=sakura_bridge",
                    "--properties=stream.capture.sink=true",
                    "--rate=48000", "--channels=2", "--format=s16",
                    "--latency=20ms", "--raw", "-",
                    stdout=write_fd,
                )
                encoder = await asyncio.create_subprocess_exec(
                    "ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "warning",
                    "-f", "s16le", "-ar", "48000", "-ac", "2", "-i", "pipe:0",
                    "-c:a", "libmp3lame", "-b:a", "128k", "-reservoir", "0",
                    "-write_xing", "0", "-id3v2_version", "0", "-flush_packets", "1",
                    "-f", "mp3", "pipe:1", stdin=read_fd, stdout=asyncio.subprocess.PIPE,
                )
            finally:
                os.close(read_fd)
                os.close(write_fd)

            while data := await asyncio.wait_for(encoder.stdout.read(1152), 5):
                for queue, writer in list(listeners.items()):
                    if queue.full():
                        LOG.info("Closing slow listener")
                        writer.transport.abort()
                        listeners.pop(queue)
                    else:
                        queue.put_nowait(data)
            LOG.warning("Audio pipeline ended; reconnecting")
        except (OSError, TimeoutError) as error:
            LOG.warning("Audio pipeline unavailable (%s); reconnecting", type(error).__name__)
        finally:
            for process in (recorder, encoder):
                if process and process.returncode is None:
                    with suppress(ProcessLookupError):
                        process.kill()
                    if process.stdout:
                        await process.stdout.read()
                    await process.wait()
        await asyncio.sleep(1)


async def serve():
    secret = os.environ.get("SAKURA_SIGNING_KEY", "")
    if len(secret) < 32:
        raise SystemExit("Set SAKURA_SIGNING_KEY to a randomly generated secret")
    listeners = {}
    active = 0

    async def client(reader, writer):
        nonlocal active
        if active >= MAX_CONNECTIONS:
            writer.close()
            return
        active += 1
        queue = asyncio.Queue(CLIENT_QUEUE)
        try:
            writer.transport.set_write_buffer_limits(high=8192)
            request = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 3)
            method, target, _ = request.split(b"\r\n", 1)[0].decode("ascii").split()
            url = urlsplit(target)
            credentials = re.fullmatch(r"exp=([0-9]{1,12})&sig=([0-9a-f]{64})", url.query)
            status = "404 Not Found"
            if url.path == STREAM_PATH and method in ("GET", "HEAD") and credentials:
                import hmac
                expires, supplied = credentials.groups()
                now = int(time.time())
                if now <= int(expires) <= now + 3600 and hmac.compare_digest(
                    supplied, signature(secret, expires)
                ):
                    status = "200 OK"
            writer.write((
                f"HTTP/1.1 {status}\r\nConnection: close\r\n"
                "Cache-Control: private, no-store, no-transform\r\n"
                "Content-Type: audio/mpeg\r\n"
                "Transfer-Encoding: chunked\r\n"
                "X-Accel-Buffering: no\r\n\r\n"
            ).encode("ascii"))
            await asyncio.wait_for(writer.drain(), 2)
            if status != "200 OK" or method == "HEAD":
                return
            LOG.info("Listener connected")
            listeners[queue] = writer
            while not writer.is_closing():
                data = await asyncio.wait_for(queue.get(), 15)
                writer.write(f"{len(data):X}\r\n".encode() + data + b"\r\n")
                await asyncio.wait_for(writer.drain(), 2)
        except (OSError, ValueError, EOFError, TimeoutError, asyncio.LimitOverrunError):
            pass
        finally:
            if listeners.pop(queue, None) is not None:
                LOG.info("Listener disconnected")
            active -= 1
            writer.transport.abort()

    port = int(os.getenv("SAKURA_PORT", "8787"))
    server = await asyncio.start_server(client, "127.0.0.1", port, limit=8192)
    LOG.info("Listening on loopback port %s with source %s", port, SOURCE)
    async with server, asyncio.TaskGroup() as tasks:
        tasks.create_task(capture(listeners))
        tasks.create_task(server.serve_forever())


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    asyncio.run(serve())
