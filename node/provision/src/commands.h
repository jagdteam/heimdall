// The typed provisioning commands (STATUS, LOCK CONFIG, GENKEY, PUBKEY, SIGN TEST, LOCK DATA).
// main.cpp lists them; each re-reads the chip and refuses unless the state is what its step expects.
#pragma once

namespace provision {

void printStatus();
void handle(char* line);

}  // namespace provision
