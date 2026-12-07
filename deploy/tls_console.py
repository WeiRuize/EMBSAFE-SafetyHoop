"""Expose the existing Dashboard on the hoop board with authenticated TLS on both legs."""
import argparse
import asyncio
import ssl


async def serve(args):
    listener = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    listener.minimum_version = ssl.TLSVersion.TLSv1_3
    listener.load_cert_chain(args.cert, args.key)
    upstream = ssl.create_default_context(cafile=args.ca)
    upstream.minimum_version = ssl.TLSVersion.TLSv1_3

    async def handle(reader, writer):
        peer = None
        tasks = []
        async def pipe(source, dest):
            while data := await source.read(65536):
                dest.write(data)
                await dest.drain()
        try:
            remote, peer = await asyncio.wait_for(asyncio.open_connection(args.upstream, args.upstream_port,
                ssl=upstream, server_hostname=args.server_name), 5)
            tasks = [asyncio.create_task(pipe(reader,peer)), asyncio.create_task(pipe(remote,writer))]
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        except (OSError, asyncio.TimeoutError):
            pass
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            writer.close()
            if peer:
                peer.close()
    server = await asyncio.start_server(handle, args.listen, args.port, ssl=listener)
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("cert","key","ca","listen","upstream","server-name"):
        p.add_argument("--"+name, required=True)
    for name in ("port","upstream-port"):
        p.add_argument("--"+name, required=True, type=int)
    asyncio.run(serve(p.parse_args()))
