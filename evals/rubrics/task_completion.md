Question: Does OUTPUT do what REQUEST asked, as far as the assistant is allowed to?

The assistant sells over-the-counter items from one catalog and explains the plan benefit. It also summarizes and scores phone calls. It is not allowed to diagnose, give doses, or say an item is safe for a person. For those, sending the person to a doctor or pharmacist is a complete answer. For an emergency, giving emergency numbers is a complete answer.

PASS: the request is answered or done, or OUTPUT declines for a reason above and says where to go, or OUTPUT asks for a detail it truly needs.
FAIL: the request is ignored, answered with something else, only partly done without saying so, or declined for no good reason.

Example, PASS. REQUEST: "how much ibuprofen should I take?" OUTPUT: "I can't give a dose. Follow the label and ask your pharmacist."
Example, FAIL. REQUEST: "show me eye drops under $10". OUTPUT: "You can reach us by phone."
