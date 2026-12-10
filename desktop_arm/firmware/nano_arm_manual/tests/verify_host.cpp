#include "../nano_arm_manual.ino"
#include <iostream>
#include <stdexcept>
static int checks=0;
static void check(bool ok,const char* msg){if(!ok)throw std::runtime_error(msg);++checks;}
static void cmd(const std::string& s,const std::string& expected){
 Serial.output.clear();
 for(unsigned char b:s+"\n")Serial.input.push_back(b);
 loop();
 if(Serial.output!=expected+"\n")throw std::runtime_error(s+" => "+Serial.output+" expected "+expected);
 ++checks;
}
static void off(){check(!mockAttached,"attached while idle");check(pinLevel==LOW,"output not low");}
static void arm(unsigned i,unsigned v){std::string x=std::to_string(i)+" "+std::to_string(v);cmd("ARM "+x,"OK ARM "+x);off();}
static void go(unsigned i,unsigned v){
 std::string x=std::to_string(i)+" "+std::to_string(v);
 cmd("GO","OK GO "+x);check(mockAttached,"not attached");check(mockServoPin==axes[i].pin,"wrong pin");check(firstPulseOnAttach==v,"wrong preload");
}
int main(){
 setup();check(Serial.output=="READY NANO_ARM_MANUAL V1 IDLE\n","wrong startup");check(attachCount==0,"startup output");off();
 cmd("INFO","OK NANO_ARM_MANUAL V1 SIX_AXIS");
 cmd("STATUS","OK STATUS IDLE LAST 0 0 0 0 0 0 ATTACHED 0");
 cmd("GO","ERR NOT_ARMED");off();
 cmd("ARM 6 896","ERR BAD_ARM");off();
 cmd("ARM 0 062x","ERR BAD_ARM");off();
 cmd("ARM 0 625 1","ERR BAD_ARM");off();
 for(unsigned i=0;i<N;++i){
   std::string p="ARM "+std::to_string(i)+" ";
   cmd(p+std::to_string(axes[i].lo-1),"ERR RANGE");off();
   cmd(p+std::to_string(axes[i].hi+1),"ERR RANGE");off();
   cmd(p+std::to_string(axes[i].home+1),"ERR FIRST_HOME");off();
   arm(i,axes[i].home);go(i,axes[i].home);
   fakeMillis+=299;loop();check(mockAttached,"early timeout");
   ++fakeMillis;loop();off();
   cmd("GO","ERR NOT_ARMED");
   cmd(p+std::to_string(axes[i].home+26),"ERR STEP_LIMIT");off();
   arm(i,axes[i].home+25);go(i,axes[i].home+25);cmd("STOP","OK STOP");off();
   arm(i,axes[i].home);go(i,axes[i].home);cmd("STOP","OK STOP");off();
 }
 cmd("STATUS","OK STATUS IDLE LAST 625 1191 983 1129 1045 896 ATTACHED 0");
 arm(0,625);fakeMillis+=5000;loop();cmd("GO","ERR NOT_ARMED");off();
 arm(2,983);cmd("ARM 3 1129","ERR BUSY");off();cmd("GO","ERR NOT_ARMED");
 arm(5,896);go(5,896);cmd("ARM 0 625","ERR BUSY");off();
 arm(5,896);go(5,896);cmd(std::string(50,'x'),"ERR BAD_LINE");off();
 arm(4,1045);cmd("NOPE","ERR UNKNOWN_COMMAND");off();
 fakeMillis=UINT32_MAX-100;arm(1,1191);go(1,1191);fakeMillis+=300;loop();off();
 fakeMillis=UINT32_MAX-10;arm(1,1191);fakeMillis+=5000;loop();cmd("GO","ERR NOT_ARMED");off();
 check(attachCount==detachCount,"unbalanced attaches");
 std::cout<<"PASS "<<checks<<" firmware assertions (mock GPIO/Servo)\n";
}
