# Halden Group Information Security Requirements for Vendors

Policy ID: POL-SEC-002 · Version 3.0 · Owner: Information Security · Fictional sample policy

## 1. Certification

1.1 Vendors that process confidential, personal or financial data must hold a
current SOC 2 Type II report or ISO/IEC 27001 certificate covering the
product in scope.

1.2 Vendors that process only public or internal data should hold one of the
above; if not, they must complete the Halden security questionnaire.

## 2. Encryption

2.1 Data must be encrypted in transit with TLS 1.2 or later.

2.2 Data at rest must be encrypted with AES-256 or an equivalent algorithm.

## 3. Access control

3.1 The product must support single sign-on through SAML 2.0 or OpenID
Connect for more than 10 users.

3.2 Vendor staff access to customer data must be limited to named roles,
logged, and reviewed at least quarterly.

## 4. Incidents

4.1 The vendor must notify Halden Group of a security incident affecting
Halden data within 72 hours of becoming aware of it.

4.2 The vendor must allow Halden Group, or an auditor it appoints, to review
security evidence at least once a year.

## 5. Sub-processors

5.1 The vendor must publish its sub-processors and give at least 30 days'
notice before adding a new one, with a right to object.
