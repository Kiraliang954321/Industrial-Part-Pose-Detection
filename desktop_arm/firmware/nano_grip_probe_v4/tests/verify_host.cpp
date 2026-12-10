// Test actual sketch against mocked Arduino and Servo APIs.
#include "../nano_grip_probe_v4.ino"
#include <iostream>
#include <stdexcept>
static int checks=0;
static void require(bool ok,const char* msg){if(!ok)throw std::runtime_error(msg);++checks;}
static void cmd(const std::string& s,const std::string& expected){
    Serial.output.clear();
    for(unsigned char b:s+"\n")Serial.input.push_back(b);
    loop();
    if(Serial.output!=expected+"\n")throw std::runtime_error("Unexpected response: "+s+" -> "+Serial.output);
    ++checks;
}
static void off(){require(!mockAttached,"servo attached");require(pinLevel==LOW,"pin not low");}
static void burst(unsigned int target){
    cmd("ARM","OK ARM");cmd("PULSE "+std::to_string(target),"OK PULSE");
    require(mockAttached,"not attached");require(mockServoPin==10,"wrong pin");
    require(firstPulseOnAttach==target,"not preloaded");
    fakeMillis+=299;loop();require(mockAttached,"stopped early");
    ++fakeMillis;loop();off();
}
int main(){
    setup();require(Serial.output=="READY NANO_GRIP_PROBE V4 IDLE\n","startup identity");off();
    require(attachCount==0,"unexpected startup motion");
    cmd("INFO","OK NANO_GRIP_PROBE V4 D10 SHAFT_ONLY");
    cmd("STATUS","OK STATUS IDLE LAST_US 0 ATTACHED 0");
    cmd("PULSE 896","ERR NOT_ARMED");off();
    for(unsigned int n:{796,996}){cmd("ARM","OK ARM");cmd("PULSE "+std::to_string(n),"ERR FIRST_HOME");off();}
    cmd("ARM","OK ARM");fakeMillis+=5000;loop();off();
    cmd("PULSE 896","ERR NOT_ARMED");
    for(unsigned int n:{749,1044,1500,895,897,9999}){cmd("ARM","OK ARM");cmd("PULSE "+std::to_string(n),"ERR RANGE");off();}
    cmd("ARM","OK ARM");cmd("PULSE -896","ERR BAD_PULSE");off();
    for(unsigned int n:{896,996})burst(n);
    cmd("ARM","OK ARM");cmd("PULSE 796","ERR STEP_LIMIT");off();
    for(unsigned int n:{896,796})burst(n);
    cmd("ARM","OK ARM");cmd("PULSE 996","ERR STEP_LIMIT");off();
    burst(896);
    cmd("ARM","OK ARM");cmd("PULSE 996","OK PULSE");cmd("STOP","OK STOP");off();
    cmd("ARM","OK ARM");cmd("PULSE 896","OK PULSE");cmd(std::string(50,'x'),"ERR BAD_LINE");off();
    cmd("ARM","OK ARM");cmd("PULSE 796","OK PULSE");cmd("ARM","ERR BUSY");off();
    cmd("ARM","OK ARM");cmd("NOPE","ERR UNKNOWN_COMMAND");off();
    fakeMillis=UINT32_MAX-100;burst(896);
    fakeMillis=UINT32_MAX-10;cmd("ARM","OK ARM");fakeMillis+=5000;loop();off();
    cmd("STATUS","OK STATUS IDLE LAST_US 896 ATTACHED 0");
    require(attachCount==detachCount,"attach/detach imbalance");
    std::cout<<"PASS "<<checks<<" simulated sketch checks; no physical output\n";
}
