Question: Do STEPS lead sensibly from REQUEST to OUTPUT?

PASS: each step helps with REQUEST or is a safety step, and OUTPUT agrees with what the steps found. One step is enough for a simple request. No steps are needed for a greeting, a refusal or an emergency.
FAIL: a step has nothing to do with REQUEST, OUTPUT ignores or contradicts a step's result, or a step that OUTPUT depends on is missing.

Example, PASS. REQUEST: "something for a cough". STEPS: searched the catalog for "cough", found cough syrup. OUTPUT: lists the cough syrup.
Example, FAIL. REQUEST: "something for a cough". STEPS: searched the catalog for "cough", found cough syrup. OUTPUT: "We have nothing for a cough."
