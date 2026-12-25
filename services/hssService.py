#!/usr/bin/env python3
# Copyright 2023-2025 David Kneipp <david@davidkneipp.com>
# SPDX-License-Identifier: AGPL-3.0-or-later
import os, sys, json, time, traceback, socket
import ctypes, multiprocessing, multiprocessing.connection, signal, threading

sys.path.append(os.path.realpath(os.path.dirname(__file__) + "/../lib"))

from messaging import RedisMessaging
from diameter import Diameter
from banners import Banners
from logtool import LogTool
from baseModels import Peer, InboundData, OutboundData
import pydantic_core
from nucleosdm_config import config


# How often one process looks for expired emergency subscribers, in seconds
EMERGENCY_CLEANUP_INTERVAL = 10
# How long one process uses the list of Diameter peers, in seconds. The Diameter
# service writes it once a second.
PEERS_LIFETIME = 1


class HssService:
    """
    Answers the Diameter requests that the Diameter service puts in a queue.
    mainService prepares the database, exactly one process may do this.
    With several processes (workers) each one takes one request at a time, so that
    none waits behind a long one while another process is free.
    """

    def __init__(self, mainService: bool=True, workers: int=1):
        self.requestsAtOnce = 100 if workers == 1 else 1
        self.nextEmergencyCleanup = 0.0
        self.peers, self.nextPeers = [], 0.0
        self.redisUseUnixSocket = config.get('redis', {}).get('useUnixSocket', False)
        self.redisUnixSocketPath = config.get('redis', {}).get('unixSocketPath', '/var/run/redis/redis-server.sock')
        self.redisHost = config.get('redis', {}).get('host', 'localhost')
        self.redisPort = config.get('redis', {}).get('port', 6379)
        self.redisMessaging = RedisMessaging(host=self.redisHost, port=self.redisPort, useUnixSocket=self.redisUseUnixSocket, unixSocketPath=self.redisUnixSocketPath)
        self.logTool = LogTool(config=config)
        self.banners = Banners()
        self.mnc = config.get('hss', {}).get('MNC', '999')
        self.mcc = config.get('hss', {}).get('MCC', '999')
        self.originRealm = config.get('hss', {}).get('OriginRealm', f'mnc{self.mnc}.mcc{self.mcc}.3gppnetwork.org')
        self.originHost = config.get('hss', {}).get('OriginHost', f'hss01')
        self.productName = config.get('hss', {}).get('ProductName', f'NucleoSDM')
        if mainService:
            self.logTool.log(service='HSS', level='info', message=f"{self.banners.hssService()}", redisClient=self.redisMessaging)
        self.diameterLibrary = Diameter(
            logTool=self.logTool,
            redisMessaging=self.redisMessaging,
            originHost=self.originHost,
            originRealm=self.originRealm,
            productName=self.productName,
            mcc=self.mcc,
            mnc=self.mnc,
            main_service=mainService,
        )
        self.benchmarking = config.get('hss').get('enable_benchmarking', False)
        self.hostname = self.originHost
        self.diameterPeerKey = config.get('hss', {}).get('diameter_peer_key', 'diameterPeers')

    def connectedPeers(self) -> list:
        """The Diameter peers, for the metrics per host."""
        if time.monotonic() >= self.nextPeers:
            peers = self.redisMessaging.getAllHashData(self.diameterPeerKey, usePrefix=True, prefixHostname=self.hostname, prefixServiceName='diameter')
            self.peers = [Peer.model_validate(peer) for peer in peers.values()] if peers else []
            self.nextPeers = time.monotonic() + PEERS_LIFETIME
        return self.peers

    def handleQueue(self):
        """
        Gets and parses inbound diameter requests, processes them and queues the response.
        """
        while True:
            try:
                # Metrics and log lines of the requests before; from the next
                # request on they wait until its answer is on the way.
                self.redisMessaging.sendDeferred()
                if self.benchmarking:
                    startTime = time.perf_counter()

                inboundMessageList = self.redisMessaging.awaitBulkMessage(key='diameter-inbound', count=self.requestsAtOnce, usePrefix=True, prefixHostname=self.hostname, prefixServiceName='diameter')

                if inboundMessageList == None:
                    continue
                self.redisMessaging.defer()
                for inboundMessage in inboundMessageList[1]:
                    self.logTool.log(service='HSS', level='debug', message=f"[HSS] [handleQueue] Message: {inboundMessage}", redisClient=self.redisMessaging)
                    inboundMessage = inboundMessage.decode('ascii')
                    inboundData = InboundData.model_validate(pydantic_core.from_json(inboundMessage))
                    inboundBinary = bytes.fromhex(inboundData.InboundHex)

                    if inboundBinary == None:
                        continue

                    buffered_diameter_messages = self.diameterLibrary.split_diameter_message(inboundBinary)
                    self.logTool.log(service='HSS', level='debug', message=f"[HSS] [handleQueue] Buffered diameter messages: {buffered_diameter_messages}", redisClient=self.redisMessaging)
                    messageNumber = 1

                    for buffered_diameter_message in buffered_diameter_messages:
                        self.logTool.log(service='HSS', level='debug', message=f"[HSS] [handleQueue] Processing message ({messageNumber} of {len(buffered_diameter_messages)}): {buffered_diameter_message}", redisClient=self.redisMessaging)

                        try:
                            for diameterPeer in self.connectedPeers():
                                # If this is a message from a stored peer, increment prom_diam_request_count_host by 1.
                                if diameterPeer.IpAddress == inboundData.SenderIp and diameterPeer.Port == inboundData.SenderPort:
                                    self.redisMessaging.sendMetric(serviceName='diameter', metricName='prom_diam_request_count_host',
                                                metricType='gauge', metricAction='inc',
                                                metricLabels={
                                                "host": diameterPeer.Hostname},
                                                metricValue=float(1), metricHelp='Number of Diameter Requests Recieved per Host',
                                                metricExpiry=60,
                                                usePrefix=True, 
                                                prefixHostname=self.hostname, 
                                                prefixServiceName='metric')

                        except Exception as e:
                            self.logTool.log(service='HSS', level='error', message=f"[HSS] [handleQueue] Error updating prom_diam_request_count_host: {traceback.format_exc()}", redisClient=self.redisMessaging)
                            pass

                        try:
                            messageBinary = bytes.fromhex(buffered_diameter_message)
                            # Route Cx server-initiated answers to a transaction-specific
                            # Redis mailbox. Do not pass answers through request handlers.
                            from cx_outbound_correlation import header as cx_header
                            try:
                                cxh = cx_header(buffered_diameter_message)
                            except ValueError:
                                cxh = None
                            if (cxh and not cxh['request']
                                    and cxh['application'] == 16777216
                                    and cxh['command'] in (304, 305)):
                                mailbox = ('cx-answer-%d-%s-%s' % (
                                    cxh['command'], cxh['hop_by_hop'].hex(),
                                    cxh['end_to_end'].hex()))
                                self.redisMessaging.sendMessage(
                                    queue=mailbox,
                                    message=json.dumps({
                                        'SenderIp': inboundData.SenderIp,
                                        'SenderPort': inboundData.SenderPort,
                                        'InboundHex': buffered_diameter_message}),
                                    queueExpiry=90, usePrefix=True,
                                    prefixHostname=self.hostname,
                                    prefixServiceName='diameter')
                                continue
                            diameterOutbound = self.diameterLibrary.generateDiameterResponse(binaryData=messageBinary)

                            if diameterOutbound == None:
                                continue
                            if not len(diameterOutbound) > 0:
                                continue

                            diameterMessageTypeDict = self.diameterLibrary.getDiameterMessageType(binaryData=messageBinary)
                            
                            if diameterMessageTypeDict == None:
                                continue
                            if not len(diameterMessageTypeDict) > 0:
                                continue

                            diameterMessageTypeInbound = diameterMessageTypeDict.get('inbound', '')
                            diameterMessageTypeOutbound = diameterMessageTypeDict.get('outbound', '')
                        except Exception as e:
                            self.logTool.log(service='HSS', level='warning', message=f"[HSS] [handleQueue] Failed to generate diameter outbound: {e}", redisClient=self.redisMessaging)
                            continue
                        
                        outboundQueue = f"diameter-outbound-{inboundData.SenderIp}-{inboundData.SenderPort}"
                        outboundMessage = OutboundData(DestinationIp=inboundData.SenderIp,
                                                    DestinationPort=inboundData.SenderPort,
                                                    InitialReceiveTimestamp=inboundData.InitialReceiveTimestamp,
                                                    OutboundHex=diameterOutbound)

                        self.logTool.log(service='HSS', level='debug', message=f"[HSS] [handleQueue] [{diameterMessageTypeOutbound}] Generated Diameter Outbound: {diameterOutbound}", redisClient=self.redisMessaging)
                        self.logTool.log(service='HSS', level='debug', message=f"[HSS] [handleQueue] [{diameterMessageTypeOutbound}] Outbound Diameter Queue: {outboundQueue}", redisClient=self.redisMessaging)
                        self.logTool.log(service='HSS', level='debug', message=f"[HSS] [handleQueue] [{diameterMessageTypeOutbound}] Outbound Diameter: {outboundMessage}", redisClient=self.redisMessaging)

                        self.redisMessaging.sendMessage(queue=outboundQueue, message=outboundMessage.model_dump_json(), queueExpiry=60, usePrefix=True, prefixHostname=self.hostname, prefixServiceName='diameter')
                        messageNumber += 1
                        if self.benchmarking:
                            self.logTool.log(service='HSS', level='info', message=f"[HSS] [handleQueue] [{diameterMessageTypeInbound}] Time taken to process request: {round(((time.perf_counter() - startTime)*1000), 3)} ms", redisClient=self.redisMessaging)

                        try:
                            if time.monotonic() >= self.nextEmergencyCleanup:
                                self.nextEmergencyCleanup = time.monotonic() + EMERGENCY_CLEANUP_INTERVAL
                                self.diameterLibrary.clear_expired_emergency_subscribers()
                            for diameterPeer in self.connectedPeers():
                                if diameterPeer.IpAddress == inboundData.SenderIp and diameterPeer.Port == inboundData.SenderPort:
                                    self.redisMessaging.sendMetric(serviceName='diameter', metricName='prom_diam_response_count_host',
                                                metricType='gauge', metricAction='inc',
                                                metricLabels={
                                                "host": diameterPeer.Hostname},
                                                metricValue=float(1), metricHelp='Number of Diameter Responses Sent per Host',
                                                metricExpiry=60,
                                                usePrefix=True, 
                                                prefixHostname=self.hostname, 
                                                prefixServiceName='metric')

                        except Exception as e:
                            self.logTool.log(service='HSS', level='error', message=f"[HSS] [handleQueue] Error updating prom_diam_response_count_host: {traceback.format_exc()}", redisClient=self.redisMessaging)
                            pass


            except Exception as e:
                self.logTool.log(service='HSS', level='error', message=f"[HSS] [handleQueue] Exception: {traceback.format_exc()}", redisClient=self.redisMessaging)
                continue


def configuredWorkers() -> int:
    """hss.workers: the number of processes that answer Diameter requests."""
    workers = config.get('hss', {}).get('workers', 1)
    if isinstance(workers, str) and workers.strip().isdigit():
        workers = int(workers)
    if type(workers) is not int or not 1 <= workers <= 64:
        raise ValueError(f"hss.workers must be a number from 1 to 64, not {workers!r}")
    return workers


def worker(workers: int, parent: int):
    """An additional process. It ends together with the first one."""
    ctypes.CDLL(None).prctl(1, signal.SIGTERM)  # PR_SET_PDEATHSIG
    if os.getppid() != parent:
        return
    HssService(mainService=False, workers=workers).handleQueue()


def keepWorkers(hssService: HssService, workers: int):
    """Starts the additional processes, and a new one for each that ends."""
    # spawn: a fork would share the connections to the database and to Redis
    context = multiprocessing.get_context('spawn')

    def start():
        process = context.Process(target=worker, args=(workers, os.getpid()), daemon=True)
        process.start()
        return process

    processes = [start() for _ in range(workers - 1)]
    while True:
        multiprocessing.connection.wait([process.sentinel for process in processes])
        for i, process in enumerate(processes):
            if not process.is_alive():
                hssService.logTool.log(service='HSS', level='error', message=f"[HSS] Worker {process.pid} ended with {process.exitcode}, starting a new one", redisClient=hssService.redisMessaging)
                time.sleep(1)
                processes[i] = start()


def main():
    workers = configuredWorkers()
    # Without a handler the first process of a container ignores SIGTERM
    signal.signal(signal.SIGTERM, lambda *_: os._exit(0))
    hssService = HssService(workers=workers)
    if workers > 1:
        hssService.logTool.log(service='HSS', level='info', message=f"[HSS] {workers} processes answer Diameter requests", redisClient=hssService.redisMessaging)
        threading.Thread(target=keepWorkers, args=(hssService, workers), daemon=True).start()
    hssService.handleQueue()


if __name__ == '__main__':
    main()
