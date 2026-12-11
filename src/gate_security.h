#pragma once

#include <WebServer.h>
#include "smart_home_protocol.h"

namespace GateSecurity {
void begin();
String wifiPassword();
void bindDashboard(WebServer &server);
void bindWiredCamera(void (*dispatch)(const SmartHomeNet::CamEventPacket &));
bool dashboardAuthorized(WebServer &server, bool operatorOnly);
bool redeem(const char *token, uint32_t nowMs);
bool lockedDown();
void knownFace();
void unknownFace(uint32_t nowMs);
bool poll(uint32_t nowMs);
void clockSynchronized(uint64_t epoch);
} // namespace GateSecurity
