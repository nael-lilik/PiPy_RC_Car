"""Simple WebSocket client to print incoming messages (for testing rc_brain)."""
import asyncio
import websockets

async def main():
    uri = 'ws://localhost:8765'
    async with websockets.connect(uri) as ws:
        print('connected to', uri)
        try:
            async for msg in ws:
                print('RECV:', msg)
        except Exception as e:
            print('ws ended', e)

if __name__ == '__main__':
    asyncio.run(main())
