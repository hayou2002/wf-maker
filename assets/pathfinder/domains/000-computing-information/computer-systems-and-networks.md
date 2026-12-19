# Computer systems and networks
Domain: Computing and information
Use for: how computers and the internet work, slow or broken devices, Wi-Fi and connection problems, hardware choices.
Related: 000-computing-information/cybersecurity, 000-computing-information/software-engineering, 600-technology/engineering

## Key ideas
- **Memory hierarchy**: cache, RAM, then storage; each step down is bigger, cheaper and far slower.
- **Operating system kernel**: schedules processes, manages memory and stands between programs and hardware.
- **Virtual memory**: each process sees its own address space; when RAM runs short the system pages to disk and slows.
- **TCP/IP stack**: link, IP (addressing and routing), TCP or UDP (transport), then applications such as HTTP.
- **DNS**: turns names into IP addresses; many "the internet is down" problems are DNS problems.
- **NAT**: home devices share one public address, which is why port forwarding exists.
- **Bottleneck**: the slowest component sets the speed of the whole system.
- **TLS**: encrypts traffic in transit; it is what the padlock in a browser means.

## Distinctions experts make
- **Latency vs bandwidth vs throughput**: delay per message, maximum capacity, and what actually gets through.
- **TCP vs UDP**: reliable and ordered, or fast with no guarantees.
- **RAM vs storage**: working memory lost at power-off, and files that persist.
- **Wi-Fi vs internet**: the local radio link, and the connection beyond the router.
- **Process vs thread**: an isolated running program, and a lighter unit that shares its memory.
- **Megabit vs megabyte**: line speeds are quoted in bits, file sizes in bytes; the factor is eight.

## Named methods
- **Layered troubleshooting**: work up from the physical link to IP, then DNS, then the application.
- **ping, traceroute, nslookup**: test reachability, the path taken, and name resolution.
- **Known-good swap**: replace one part with one that is known to work.
- **Reading logs and error codes first**: the system usually says what failed.
- **Profiling**: measure where time goes before upgrading anything.
- **Amdahl's law**: speeding up one part helps only as much as that part's share of the total.

## Classic traps
- Blaming the internet provider when the fault is Wi-Fi signal or DNS.
- Buying more RAM or cores when the bottleneck is disk or network.
- Comparing a speed in megabits with a file size in megabytes.
- Restarting to clear the symptom without noting what changed beforehand.
- Assuming the network is reliable, fast and secure (the fallacies of distributed computing).
