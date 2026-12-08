# Classification eval: classify-v1 on ollama/qwen2.5:14b
_2026-12-08 11:25 UTC; 87 templates, 62 golden patterns, 0 templates without a label_

| | keyword baseline | LLM agent |
|---|---|---|
| category accuracy (ticket-weighted) | 0.9715 | 0.9827 |
| category accuracy (per template) | 0.9195 | 0.9885 |
| safety-flag accuracy (ticket-weighted) | 0.8184 | 0.7798 |
| templates answered | 87 | 87 |
| format compliance | n/a | 100% |
| API calls / failed | 0 | 15 / 0 |
| tokens in / out | 0 | 17,886 / 6,799 |
| cost (USD) | 0 | 0.0000 |
| mean latency per call | 0 | 210.6s |
| **held-out** category accuracy (30 unseen descriptions) | 0.4333 | 0.9 |
| **held-out** safety-flag accuracy | 0.7333 | 0.9 |

**Promotion gate: FAIL** (category >= 0.97, safety >= 0.9, format 100%)

## Keyword baseline: disagreements with the golden labels

| template | tickets | predicted | safety | golden | safety | note |
|---|---|---|---|---|---|---|
| wasp nest forming on <bldg> exterior, near entrance. | 210 | Pest Control | False | Pest Control | true | sting risk at an entrance |
| elevator <asset> stuck between floors # and #. no one inside (confirmed). | 204 | Elevator | True | Elevator | false | no one inside (confirmed) |
| emergency exit sign burnt out, <bldg> # floor east stairwell. | 191 | Fire & Life Safety | False | Fire & Life Safety | true | egress safety |
| trash overflowing in kitchen area <bldg> | 187 | Cleaning & Janitorial | True | Cleaning & Janitorial | false |  |
| wheelchair-accessible elevator in <bldg> has expired inspection certificate (noticed today). | 185 | Elevator | False | Elevator | true | uncertified lift in service |
| tailgating incident reported at <bldg> loading dock. review camera footage. | 180 | Security & Access | True | Security & Access | false | security incident; not a physical hazard |
| alarm going off <bldg> no apparent reason | 159 | None | False | Fire & Life Safety | true | ambiguous: could be an intrusion alarm |
| breaker keeps tripping in server room #. critical — affects production systems. | 137 | Electrical | True | Electrical | false | business-critical but not a hazard to people |
| parking lot pothole getting larger. near spot #. | 136 | General Maintenance | False | General Maintenance | true | growing pothole: trip and vehicle hazard |
| a/c leaking water onto the carpet near cubicle #. <bldg>. | 117 | HVAC | True | HVAC | false |  |
| emergency lighting test failed in stairwell a, <bldg>. | 32 | Electrical | False | Fire & Life Safety | true | judgment call: emergency lighting is a life-safety system; keyword rules say Electrical |
| emergency lighting test failed in stairwell c, <bldg>. | 28 | Electrical | False | Fire & Life Safety | true | judgment call: emergency lighting is a life-safety system; keyword rules say Electrical |
| emergency lighting test failed in stairwell north, <bldg>. | 26 | Electrical | False | Fire & Life Safety | true | judgment call: emergency lighting is a life-safety system; keyword rules say Electrical |
| emergency lighting test failed in stairwell south, <bldg>. | 23 | Electrical | False | Fire & Life Safety | true | judgment call: emergency lighting is a life-safety system; keyword rules say Electrical |
| emergency lighting test failed in stairwell b, <bldg>. | 20 | Electrical | False | Fire & Life Safety | true | judgment call: emergency lighting is a life-safety system; keyword rules say Electrical |
| breaker keeps tripping in server room #. critical — affect | 1 | Electrical | True | Electrical | false | business-critical but not a hazard to people |
| climate control | 1 | None | False | HVAC | false | swapped-row remnant |
| elevator <asset> stuck between floors # and #. no one inside | 1 | Elevator | True | Elevator | false | no one inside (confirmed) |
| elevator <asset> stuck between floors # and #. no one inside ( | 1 | Elevator | True | Elevator | false | no one inside (confirmed) |
| emergency exit sign burnt out, <bldg> # floor east stai | 1 | Fire & Life Safety | False | Fire & Life Safety | true | egress safety |
| emergency exit sign burnt out, <bldg> # floor east stair | 1 | Fire & Life Safety | False | Fire & Life Safety | true | egress safety |
| wheelchair-accessible elevator in <bldg> has expired ins | 1 | Elevator | False | Elevator | true | uncertified lift in service |

## LLM agent: disagreements with the golden labels

| template | tickets | predicted | safety | golden | safety | note |
|---|---|---|---|---|---|---|
| fire extinguisher expired in hallway near room #, <bldg>. | 209 | Fire & Life Safety | False | Fire & Life Safety | true |  |
| fire alarm triggered in <bldg>, # floor. no visible fire. possible sensor malfunction. | 208 | Fire & Life Safety | False | Fire & Life Safety | true |  |
| ant infestation in <bldg>, # floor break room. getting worse. | 202 | Pest Control | True | Pest Control | false |  |
| mice spotted in <bldg> kitchen area. droppings found in cabinets. | 193 | Pest Control | True | Pest Control | false |  |
| emergency exit sign burnt out, <bldg> # floor east stairwell. | 191 | Fire & Life Safety | False | Fire & Life Safety | true | egress safety |
| elevator making grinding noise. <bldg> main elevator. | 186 | Elevator | True | Elevator | false |  |
| tailgating incident reported at <bldg> loading dock. review camera footage. | 180 | Security & Access | True | Security & Access | false | security incident; not a physical hazard |
| door # won't lock. handle mechanism seems broken. | 175 | General Maintenance | True | Security & Access | false | lock failure is a security issue |
| badge reader at <bldg> main entrance not working. staff can't get in. | 164 | Security & Access | True | Security & Access | false |  |
| breaker keeps tripping in server room #. critical — affects production systems. | 137 | Electrical | True | Electrical | false | business-critical but not a hazard to people |
| parking lot pothole getting larger. near spot #. | 136 | General Maintenance | False | General Maintenance | true | growing pothole: trip and vehicle hazard |
| door handle broken on room #, <bldg>. | 132 | General Maintenance | True | General Maintenance | false |  |
| a/c leaking water onto the carpet near cubicle #. <bldg>. | 117 | HVAC | True | HVAC | false |  |
| breaker keeps tripping in server room #. critical — affect | 1 | Electrical | True | Electrical | false | business-critical but not a hazard to people |
| elevator <asset> stuck between floors # and #. no one inside | 1 | Elevator | True | Elevator | false | no one inside (confirmed) |
| elevator <asset> stuck between floors # and #. no one inside ( | 1 | Elevator | True | Elevator | false | no one inside (confirmed) |

## Keyword baseline, held-out: disagreements with the golden labels

| template | tickets | predicted | safety | golden | safety | note |
|---|---|---|---|---|---|---|
| strong smell of gas near the cafeteria kitchen | 1 | None | False | Fire & Life Safety | true | holdout |
| loo on 3rd flr blocked again | 1 | Security & Access | False | Plumbing | false | holdout |
| ac dripping onto the server rack in dc1 | 1 | None | False | HVAC | true | holdout |
| card reader at the side gate flashing red and won't let anyone in | 1 | None | False | Security & Access | false | holdout |
| exposed wires hanging from ceiling above reception desk | 1 | General Maintenance | False | Electrical | true | holdout |
| coffee spilled all over the stairs | 1 | Cleaning & Janitorial | False | Cleaning & Janitorial | true | holdout |
| blinds broken in the corner office | 1 | None | False | General Maintenance | false | holdout |
| the bins by the loading bay havent been emptied all week | 1 | None | False | Cleaning & Janitorial | false | holdout |
| water coming through the light fitting in the 5th floor kitchen | 1 | Electrical | False | Plumbing | true | holdout |
| fluorescent tube buzzing and flickering over my desk | 1 | None | False | Electrical | false | holdout |
| too warm in open plan area since monday | 1 | None | False | HVAC | false | holdout |
| broken glass on the car park ramp | 1 | None | False | General Maintenance | true | holdout |
| pigeons nesting above the main entrance | 1 | None | False | Pest Control | false | holdout |
| teams calls keep dropping on 2nd floor | 1 | None | False | IT & Network | false | holdout |
| urinal leaking onto floor | 1 | None | True | Plumbing | true | holdout |
| need a whiteboard mounted in room 12 | 1 | None | False | General Maintenance | false | holdout |
| door to the server room doesnt close properly anymore | 1 | General Maintenance | False | Security & Access | false | holdout |
| heater making burning smell | 1 | None | False | HVAC | true | holdout |
| wasps getting into the canteen through the window | 1 | Pest Control | False | Pest Control | true | holdout |

## LLM agent, held-out: disagreements with the golden labels

| template | tickets | predicted | safety | golden | safety | note |
|---|---|---|---|---|---|---|
| rat seen running behind the canteen fridge | 1 | Pest Control | True | Pest Control | false | holdout |
| water coming through the light fitting in the 5th floor kitchen | 1 | Electrical | True | Plumbing | true | holdout |
| broken glass on the car park ramp | 1 | Security & Access | False | General Maintenance | true | holdout |
| no power to the whole east wing | 1 | Electrical | True | Electrical | false | holdout |
| heater making burning smell | 1 | Electrical | True | HVAC | true | holdout |
