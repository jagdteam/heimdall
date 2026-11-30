"""Runs the server proper once its settings and keys are loaded: the reading
pipeline, the 5 s node state tick, the drone feed or flight replay, the
broker subscription, and the signed node state and altitude sent to the
drone laptop, until Ctrl-C or SIGTERM. __main__.py loads the settings and
calls serve().
"""

import logging
import os
import signal
import ssl
import sys
import threading
from collections.abc import Callable
from functools import partial

from heimdall_server.acks import AckSigner
from heimdall_server.altitude import NodeReference
from heimdall_server.checks import NodeKeys, ReadingChecker
from heimdall_server.handling import AckedReadings, NodeStates
from heimdall_server.laptop_messages import LaptopFeed
from heimdall_server.live_drone import LiveDronePlan, RunningLiveDrone
from heimdall_server.nodes import Nodes
from heimdall_server.pipeline import ReadingPipeline
from heimdall_server.replay import ReplayPlan, RunningReplay
from heimdall_server.settings import Settings
from heimdall_server.store import Store
from heimdall_server.subscriber import (
    AnotherServerError,
    BrokerUnreachableError,
    LoginRefusedError,
    ReadingHandlerError,
    ReadingSubscriber,
)

log = logging.getLogger("heimdall_server")


def serve(
    settings: Settings,
    keys: NodeKeys,
    signer: AckSigner,
    store: Store,
    state_store: Store,
    plan: ReplayPlan | LiveDronePlan | None,
) -> int:
    """Runs the server until Ctrl-C or SIGTERM: checks readings against keys, stores them
    in store, acks them with signer, stores each node's state every 5 s in state_store,
    follows the drone as plan says, and returns the exit code run_server (__main__.py) describes."""
    log.info("checking readings from %s", ", ".join(keys.nodes))
    nodes = Nodes()
    # Set once the server starts to stop: it ends the subscriber's worker, any
    # wait for InfluxDB in the pipeline, and the 5 s state tick together.
    stopping = threading.Event()
    pipeline = ReadingPipeline(store, ReadingChecker(keys, nodes), nodes, stopping)
    laptop = LaptopFeed(signer)
    drone = open_drone(plan, partial(nodes.reference, keys.nodes[0]), laptop)
    live = drone.receive if isinstance(drone, RunningLiveDrone) else None
    acked = AckedReadings(pipeline, nodes, signer)
    try:
        subscriber = ReadingSubscriber(settings, acked, stopping, live)
    except ssl.SSLError as error:
        log.error("MQTT_CA_FILE %s is not a CA certificate: %s", settings.ca_file, error)
        if drone:
            # Never started, but its store is open; closes it.
            drone.finish()
        return 1
    laptop.connect(subscriber.publish)
    # pipeline.start reads a node back from InfluxDB before the first tick, and
    # clears lets an operator's clear-tamper end a held tamper on the running server.
    announce = laptop.node_state
    states = NodeStates(
        nodes, keys.nodes, state_store, pipeline.start, clears=state_store, announce=announce
    )
    threading.Thread(target=states.run, args=(stopping,), name="states", daemon=True).start()
    if drone:
        drone.start(subscriber.request_stop)
    try:
        code = listen(settings, subscriber)
    finally:
        stopping.set()
        error = drone.finish() if drone else None
    if error is not None:
        log.error("the %s stopped: %s", "live drone feed" if live else "flight replay", error)
        return 1
    if code == 0:
        log.info("stopped")
    return code


def open_drone(
    plan: ReplayPlan | LiveDronePlan | None,
    reference: Callable[[int], NodeReference | None],
    laptop: LaptopFeed,
) -> RunningReplay | RunningLiveDrone | None:
    """Opens the live drone feed or the flight replay, as plan says, or None.
    The drone's altitude is corrected with reference, the node's pressure as
    the server has it; one node. Only a live flight's altitudes go to the
    drone laptop: a replayed one's old ts would mean nothing there."""
    if isinstance(plan, LiveDronePlan):
        return plan.open(reference, laptop.altitude)
    return plan and plan.open(reference)


def listen(settings: Settings, subscriber: ReadingSubscriber) -> int:
    """Runs the subscriber until Ctrl-C or SIGTERM, and returns the exit code
    run_server (__main__.py) describes, logging why when it is 1."""
    # Ctrl-C and docker stop end the server cleanly, between messages. The
    # handlers only set a flag; run() does the disconnecting.
    signal.signal(signal.SIGTERM, lambda signum, frame: subscriber.request_stop())
    signal.signal(signal.SIGINT, lambda signum, frame: subscriber.request_stop())

    try:
        subscriber.run()
    except ssl.SSLCertVerificationError as error:
        log.error(
            "cannot verify the broker's certificate against %s: %s",
            settings.ca_file,
            error.verify_message,
        )
        return 1
    except (LoginRefusedError, BrokerUnreachableError, AnotherServerError) as error:
        log.error("%s", error)
        return 1
    except ReadingHandlerError as error:
        log.error("%s", error)
        # Standard output may be a closed pipe, as with | head -1; pointing it
        # at /dev/null stops Python printing a second error when it exits.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 1
    return 0
