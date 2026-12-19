# Room Booking Platform with Mocked Payments & Email (`room-booking`)

Build a meeting room and event space booking platform with mocked payments and email notifications:
- Roles: `guest` (browse rooms and create bookings), `host` (manage rooms and view booking calendar), `facility-admin` (configure pricing, refund mocked payments, and inspect operational metrics).
- Services: Next.js frontend, `bookings-api`, `payments-mock-api`, `notifications-api` (mocked email), PostgreSQL database, and SQS/message queue for booking confirmation events.
- Auth: OAuth 2.0 / OIDC sign-in with JWT validation in every service and secure session handling.
- Non-functional: idempotent payment simulation, zero double-booking conflicts, 99.9% availability, TLS 1.3 and KMS encryption at rest.
