# Cybersecurity
Domain: Computing and information
Use for: staying safe online, passwords and accounts, scams, securing systems and software.
Related: 000-computing-information/computer-systems-and-networks, 000-computing-information/software-engineering, 300-social-sciences/law

## Key ideas
- **CIA triad**: confidentiality, integrity, availability; every security goal is one of the three.
- **Threat model**: who the attacker is, what they want and what they can do. Security is always relative to it.
- **Attack surface**: every point where an attacker can try to get in.
- **Least privilege**: give each user and program only the access the job needs.
- **Defence in depth**: several independent layers, so one failure is not a breach.
- **Multi-factor authentication**: something you know, have or are; two kinds beat one.
- **Public-key cryptography**: a public key to encrypt or verify, a private key to decrypt or sign.
- **Social engineering**: tricking a person is usually easier than breaking the technology.

## Distinctions experts make
- **Authentication vs authorization**: proving who you are, and what you are allowed to do.
- **Encryption vs hashing vs encoding**: reversible with a key, one-way, and no secrecy at all.
- **Vulnerability vs threat vs risk**: a weakness, someone who might use it, and likelihood times impact.
- **In transit vs at rest vs end-to-end**: who can read the data at each stage differs.
- **Privacy vs security vs anonymity**: control over your data, protection from attack, and hiding who you are.
- **Phishing vs spear phishing**: mass bait, and a message written for one target.

## Named methods
- **STRIDE threat modelling**: a checklist of six kinds of threat to walk through a design.
- **Password manager with unique passwords**: one breach then exposes one account.
- **Passkeys and hardware keys**: sign-in methods that resist phishing.
- **Patching**: applying updates promptly closes known holes.
- **OWASP Top 10**: the standard list of common web application flaws.
- **Incident response**: contain, eradicate, recover, then review.

## Classic traps
- Security through obscurity: relying on the design staying secret.
- Writing your own cryptography.
- Reusing one password across sites.
- Reading the padlock as "this site is honest"; it only means the link is encrypted.
- Acting on a message that creates urgency instead of going to the site directly.
- "Nobody would target me": most attacks are automated and aimed at everyone.
