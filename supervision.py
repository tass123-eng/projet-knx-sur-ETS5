"""Supervision passive des quatre exports sur une même ligne KNX."""
import asyncio
import argparse
import ipaddress
import json
import threading
import webbrowser
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from xknx import XKNX
from xknx.dpt import DPTBinary, DPTScaling, DPTTemperature
from xknx.exceptions import CommunicationError
from xknx.io import ConnectionConfig, ConnectionType
from xknx.telegram.apci import GroupValueResponse, GroupValueWrite

ROOT = Path(__file__).resolve().parent
POINTS = json.loads((ROOT / 'adresses.json').read_text(encoding='utf-8'))
lock = threading.Lock()
GAS_ADDRESS = '3/0/0'
state = {'status': 'Connexion en cours', 'values': {}, 'count': 0,
         'gas': {'incident': None, 'history': []}}


def gas_event(incident, event):
    timestamp = datetime.now(timezone.utc).isoformat()
    state['gas']['history'].append({'incident': incident, 'event': event, 'time': timestamp})
    return timestamp


def update_gas(value):
    gas = state['gas']
    incident = gas['incident']
    if value == 1 and incident is None:
        number = state['count']
        gas['incident'] = {'id': number, 'started': gas_event(number, 'Déclenchement'),
                           'acknowledged': None}
    elif value == 0 and incident is not None:
        gas_event(incident['id'], 'Fin')
        gas['incident'] = None


def receive(telegram):
    address = str(telegram.destination_address)
    if address not in POINTS or not isinstance(telegram.payload, (GroupValueWrite, GroupValueResponse)):
        return
    dpt = POINTS[address]['dpt']
    raw = telegram.payload.value
    if dpt.startswith('DPST-1-'):
        if not isinstance(raw, DPTBinary) or raw.value not in (0, 1):
            return
        value = raw.value
    elif dpt == 'DPST-5-1':
        value = DPTScaling.from_knx(raw)
    elif dpt == 'DPST-9-1':
        value = DPTTemperature.from_knx(raw)
    else:
        return
    with lock:
        state['values'][address] = value
        state['count'] += 1
        if address == GAS_ADDRESS:
            update_gas(value)


def changed(connection):
    with lock:
        state['status'] = {'CONNECTED': 'Bus connecté', 'DISCONNECTED': 'Bus déconnecté',
                           'CONNECTING': 'Connexion en cours'}.get(connection.name, connection.name)
        if connection.name != 'CONNECTED':
            state['values'].clear()


class Dashboard(BaseHTTPRequestHandler):
    def do_POST(self):
        if self.path != '/api/gaz/acquitter':
            self.send_error(404)
            return
        if self.headers.get('Content-Type') != 'application/json':
            self.send_error(415)
            return
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= 128:
                raise ValueError
            number = json.loads(self.rfile.read(size))
            if type(number) is not int:
                raise ValueError
        except (ValueError, UnicodeError):
            self.send_error(400)
            return
        with lock:
            incident = state['gas']['incident']
            if state['values'].get(GAS_ADDRESS) != 1 or incident is None or incident['id'] != number:
                status = 409
            else:
                if incident['acknowledged'] is None:
                    incident['acknowledged'] = gas_event(number, 'Acquittement')
                status = 204
        self.send_response(status)
        self.end_headers()

    def do_GET(self):
        if self.path == '/':
            data = (ROOT / 'Interface.html').read_bytes()
            mime = 'text/html; charset=utf-8'
        elif self.path == '/api/etat':
            with lock:
                data = json.dumps(state, ensure_ascii=False).encode('utf-8')
            mime = 'application/json'
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('gateway', nargs='?', default='127.0.0.1', type=ipaddress.IPv4Address)
    gateway = str(parser.parse_args().gateway)
    server = ThreadingHTTPServer(('127.0.0.1', 0), Dashboard)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f'http://127.0.0.1:{server.server_port}/'
    print(url, flush=True)
    webbrowser.open(url)
    bus = XKNX(telegram_received_cb=receive, connection_state_changed_cb=changed,
               connection_config=ConnectionConfig(connection_type=ConnectionType.TUNNELING,
                                                  gateway_ip=gateway))
    try:
        try:
            await bus.start()
        except CommunicationError as error:
            with lock:
                state['status'] = 'Bus déconnecté'
                state['values'].clear()
            print(f'Connexion KNX impossible : {error}', flush=True)
        await asyncio.Event().wait()
    finally:
        await bus.stop()
        server.shutdown()
        server.server_close()


if __name__ == '__main__':
    asyncio.run(main())
