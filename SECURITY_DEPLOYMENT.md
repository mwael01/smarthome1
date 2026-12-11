# Gate access controls

Follow the [wired setup guide](UART_DEPLOYMENT.md) to generate private credentials, upload the standard firmware, and launch the bridge. This setup uses the hub’s direct dashboard and the wired camera.

- The hub access point uses WPA2-Personal with AES-CCMP and a generated password. Keep the demonstration on an isolated or otherwise trusted network. Dashboard HTTP credentials can be visible to devices able to observe that traffic.
- Dashboard requests require a provisioned operator or viewer password. Operator changes also require the dashboard action header. Laptop verdicts use a separate HMAC key and an expiring one-use challenge. The camera authenticates its frames with a separate key.
- A guest QR carries a signed pass ID. The hub validates it against its clock and saved pass policy. A one-entry pass is consumed before actuation. Editing and reactivation keep the QR unchanged. An expired or used pass may be reactivated. Revocation is permanent. Share the QR privately because anyone holding a valid copy can present it.
- The bridge stores enrolled embeddings in its private directory. Keep that directory on storage restricted to the operator. Audits remain available from the dashboard. Export the audit trail before routine pass cleanup or key rotation.
- Check the preview and signed camera reporting with the actuator disconnected. Verify expiry, entry limits, reactivation, revocation, unauthorized HTTP requests, and independent egress before connecting the gate.
