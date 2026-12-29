"""Worker for direct-and-pcsc.ipynb. Run in its own process with a timeout."""
import argparse
import threading
import time

from smartcard.CardConnection import CardConnection
from smartcard.Exceptions import NoCardException
from smartcard.System import readers
from smartleia import LEIA, T


def check(device, name, atr, version):
    slots = {str(r): r for r in readers()}
    if name not in slots:
        raise ValueError(f'No {name!r}; available readers: {list(slots)}')
    slot = slots[name]
    probe = slot.createConnection()
    try:
        probe.connect()
    except NoCardException:
        pass
    else:
        probe.disconnect()
        raise RuntimeError(f'{name} already contains a card; stop the other relay')

    forwarded = threading.Event()
    command = [0x80, 0xCA, 0, 0, 12]

    class ObservedReader(LEIA):
        def send_APDU(self, apdu):
            response = super().send_APDU(apdu)
            if (apdu.cla, apdu.ins, apdu.p1, apdu.p2, apdu.le) == tuple(command):
                if bytes(response.data) == version.encode('ascii') and (response.sw1, response.sw2) == (0x90, 0):
                    forwarded.set()
            return response

    board = ObservedReader.open_discovered(device=device)
    try:
        board.configure_smartcard(protocol_to_use=T.T0, negotiate_pts=False, negotiate_baudrate=False)
        board.pcsc_relay()
        connection = slot.createConnection()
        for attempt in range(50):
            try:
                connection.connect(CardConnection.T0_protocol)
                break
            except NoCardException:
                if not board.pcsc_relay_thread.is_alive() or attempt == 49:
                    raise
                time.sleep(0.1)
        try:
            received_atr = bytes(connection.getATR())
            data, sw1, sw2 = connection.transmit(command)
            if not forwarded.is_set() or (received_atr.hex(), bytes(data), sw1, sw2) != (atr, version.encode('ascii'), 0x90, 0):
                raise RuntimeError('No matching GET VERSION exchange on the selected USB relay')
            print(f'PC/SC: {name}, ATR={received_atr.hex(" ")}, {version}, SW=9000', flush=True)
        finally:
            connection.disconnect()
    finally:
        if board.pcsc_relay_thread is not None:
            board.pcsc_relay_stop()
            board.pcsc_relay_thread.join()
        board.ser.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ('device', 'name', 'atr', 'version'):
        parser.add_argument(arg)
    check(**vars(parser.parse_args()))
