"""Upload sample mission and start it for testing rc_brain."""
import asyncio
import json
import websockets

MISSION = [
    {'id': 'wp1', 'lat': -6.1998, 'lon': 106.8167, 'speed': 0.6, 'approach_radius': 2.0},
    {'id': 'wp2', 'lat': -6.2001, 'lon': 106.8170, 'speed': 0.6, 'approach_radius': 2.0},
]

async def main():
    uri = 'ws://localhost:8765'
    async with websockets.connect(uri) as ws:
        print('connected to', uri)
        await ws.send(json.dumps({'type': 'mission_upload', 'mission': MISSION}))
        await asyncio.sleep(0.2)
        await ws.send(json.dumps({'type': 'start_mission'}))
        print('mission uploaded and started')
        # keep connection open to receive cmd messages if any
        try:
            async for msg in ws:
                print('RECV:', msg)
        except Exception as e:
            print('ws ended', e)

if __name__ == '__main__':
    asyncio.run(main())
