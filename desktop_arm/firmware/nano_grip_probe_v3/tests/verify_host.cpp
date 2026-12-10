// Exercise the actual sketch, with fake time and Arduino/Servo interfaces.
#include "../nano_grip_probe_v3.ino"
#include <iostream>
#include <stdexcept>
static int checks=0;
static void require(bool ok,const char* msg){
    if(!ok)throw std::runtime_error(msg);
    ++checks;
}
static void cmd(const std::string& s,const std::string& expected){
    Serial.output.clear();
    for(unsigned char b:s+"\n")Serial.input.push_back(b);
    loop();
    if(Serial.output!=expected+"\n"){
        std::cerr<<"command: "<<s<<" expected: "<<expected<<" actual: "<<Serial.output;
        throw std::runtime_error("unexpected response");
    }
    ++checks;
}
static void off(){require(!mockAttached,"servo attached");require(pinLevel==LOW,"pin not low");}
static void burst(unsigned int target){
    cmd("ARM","OK ARM");
    cmd("PULSE "+std::to_string(target),"OK PULSE");
    require(mockAttached,"not attached");
    require(mockServoPin==10,"wrong pin");
    require(firstPulseOnAttach==target,"not preloaded");
    fakeMillis+=299;loop();require(mockAttached,"stopped early");
    ++fakeMillis;loop();off();
}
int main(){
    setup();
    require(Serial.output=="READY NANO_GRIP_PROBE V3 IDLE\n","startup identity");
    require(attachCount==0,"startup attach");off();
    cmd("INFO","OK NANO_GRIP_PROBE V3 D10 BENCH_ONLY");
    cmd("STATUS","OK STATUS IDLE LAST_US 0 ATTACHED 0");
    cmd("PULSE 896","ERR NOT_ARMED");off();
    cmd("ARM","OK ARM");cmd("PULSE 896","ERR FIRST_JOG");off();
    cmd("ARM","OK ARM");cmd("PULSE 926","ERR FIRST_JOG");off();
    cmd("ARM","OK ARM");fakeMillis+=5000;loop();off();
    cmd("PULSE 896","ERR NOT_ARMED");
    cmd("ARM","OK ARM");cmd("PULSE 1500","ERR RANGE");off();
    cmd("ARM","OK ARM");cmd("PULSE 0906","OK PULSE");
    require(firstPulseOnAttach==906,"first pulse mismatch");
    cmd("STOP","OK STOP");off();
    for(unsigned int n:{916,926})burst(n);
    cmd("ARM","OK ARM");cmd("PULSE 936","ERR RANGE");off();
    cmd("ARM","OK ARM");cmd("PULSE 896","ERR STEP_LIMIT");off();
    cmd("ARM","OK ARM");cmd("PULSE 925","ERR RANGE");off();
    cmd("ARM","OK ARM");cmd("PULSE 99999","ERR BAD_PULSE");off();
    cmd("ARM","OK ARM");cmd("PULSE -896","ERR BAD_PULSE");off();
    for(unsigned int n:{916,906,896,886,876,866})burst(n);
    cmd("ARM","OK ARM");cmd("PULSE 856","ERR RANGE");off();
    cmd("ARM","OK ARM");cmd("PULSE 876","OK PULSE");
    cmd(std::string(50,'x'),"ERR BAD_LINE");off();
    cmd("ARM","OK ARM");cmd("PULSE 886","OK PULSE");
    cmd("ARM","ERR BUSY");off();
    cmd("ARM","OK ARM");cmd("NOPE","ERR UNKNOWN_COMMAND");off();
    fakeMillis=UINT32_MAX-100;
    burst(896); // timer wraps during the pulse
    fakeMillis=UINT32_MAX-10;
    cmd("ARM","OK ARM");fakeMillis+=5000;loop();off();
    cmd("STATUS","OK STATUS IDLE LAST_US 896 ATTACHED 0");
    require(attachCount==detachCount,"attach/detach imbalance");
    lastTarget=0;setup();off(); // simulate fresh command history
    burst(886); // opposite first jog also permitted
    cmd("ARM","OK ARM");cmd("PULSE 906","ERR STEP_LIMIT");off();
    std::cout<<"PASS "<<checks<<" simulated sketch checks; no physical output\n";
}
