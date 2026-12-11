#pragma once

#include <WebServer.h>
#include "smart_home_protocol.h"

namespace GateSecurity {
void begin();
String wifiPassword();
const char *ntpServer();
void bindDashboard(WebServer &server);
void bindWiredCamera(void (*dispatch)(const SmartHomeNet::CamEventPacket &));
bool dashboardAuthorized(WebServer &server, bool operatorOnly);
void audit(const char *actor, const char *action, const char *details);
bool redeem(const char *token, uint32_t nowMs);
bool lockedDown();
void knownFace();
void unknownFace(uint32_t nowMs);
bool poll(uint32_t nowMs);
void clockSynchronized(uint64_t epoch);
} // namespace GateSecurity
