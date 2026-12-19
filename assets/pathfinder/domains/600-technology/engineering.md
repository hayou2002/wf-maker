# Engineering
Domain: Technology
Use for: designing, building or fixing physical systems; structures, machines, electrics, reliability.
Related: 500-science/physics, 600-technology/home-repair-and-construction, 000-computing-information/software-engineering

## Key ideas
- **Requirements and constraints**: what it must do, and the limits of cost, size, time and regulation.
- **Factor of safety**: design capacity divided by expected load.
- **Stress and strain**: force per area, and the deformation it causes.
- **Failure modes**: overload, fatigue, buckling, corrosion and wear each need a different check.
- **Tolerance**: nothing is made exact, so say how inexact is acceptable.
- **Feedback control**: measure the output and correct the input.
- **Redundancy**: a backup for anything whose failure would be serious.
- **Interfaces**: most system problems live where subsystems meet.

## Distinctions experts make
- **Strength vs stiffness vs toughness**: resists breaking, resists bending, absorbs energy before failing.
- **Static vs dynamic load**: steady, and changing or repeated.
- **Verification vs validation**: built it right, and built the right thing.
- **Fail-safe vs fault-tolerant**: fails into a safe state, and keeps working despite a fault.
- **Open-loop vs closed-loop**: without feedback, and with it.
- **Power vs energy; torque vs power**: rate against amount; twisting force against rate of work.
- **Series vs parallel; AC vs DC**: basic circuit arrangements and kinds of current.

## Named methods
- **FMEA**: list each failure mode with its effect, severity and likelihood.
- **Fault tree analysis**: work back from a failure to the combinations that cause it.
- **Free-body diagram and back-of-envelope calculation**: before any simulation.
- **Finite element analysis**: numerical stress simulation, to be checked against tests.
- **Fishbone diagram and 5 Whys**: structured root cause analysis.
- **Design review**: independent eyes at each stage.

## Classic traps
- Unit conversion errors; the Mars Climate Orbiter was lost to one.
- Ignoring fatigue and stress concentrations at holes and corners.
- A single point of failure.
- Trusting a simulation that was never validated.
- Normalization of deviance: small anomalies accepted until one is fatal.
- Requirements creep.
- Forgetting maintenance and the humans who operate the thing.
