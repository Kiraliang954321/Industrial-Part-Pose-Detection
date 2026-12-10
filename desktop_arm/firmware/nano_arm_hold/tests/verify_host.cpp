#include "../nano_arm_hold.ino"
#include <iostream>
#include <stdexcept>
static unsigned checks=0;
static void check(bool v,const char* m){if(!v)throw std::runtime_error(m);++checks;}
static void cmd(const std::string& s,const std::string& expected){
 Serial.output.clear();for(unsigned char b:s+"\n")Serial.input.push_back(b);loop();
 if(Serial.output!=expected+"\n")throw std::runtime_error(s+" => "+Serial.output+" expected "+expected);
 ++checks;
}
static void mask(unsigned m){
 check(activeMask==m,"wrong mask");
 for(unsigned i=0;i<N;++i)check(motors[i].attached()==bool(m&(1u<<i)),"wrong attached axis");
}
static void ping(){cmd("PING","OK PING");}
static void arm(unsigned i,unsigned v){auto t=std::to_string(i)+" "+std::to_string(v);cmd("ARM "+t,"OK ARM "+t);}
static void go(unsigned i,unsigned v){
 auto t=std::to_string(i)+" "+std::to_string(v);cmd("GO","OK GO "+t);
 check(motors[i].pin==axes[i].pin,"wrong pin");check(motors[i].pulse==v,"wrong pulse");check(targets[i]==v,"wrong target");
}
static void stop(){cmd("STOP","OK STOP");mask(0);check(cap==1,"limit not reset");}
int main(){
 setup();check(Serial.output=="READY NANO_ARM_MANUAL V2 IDLE\n","startup");mask(0);check(attachCount==0,"startup motion");
 cmd("INFO","OK NANO_ARM_MANUAL V2 HOLD");
 cmd("STATUS","OK STATUS IDLE LAST 0 0 0 0 0 0 MASK 0 LIMIT 1");
 cmd("GO","ERR NOT_ARMED");mask(0);
 cmd("ARM 0 625","ERR NO_LEASE");mask(0);
 ping();cmd("ARM 6 896","ERR BAD_ARM");mask(0);
 ping();cmd("LIMIT 7","ERR BAD_LIMIT");mask(0);
 for(unsigned i=0;i<N;++i){
  auto prefix="ARM "+std::to_string(i)+" ";
  ping();cmd(prefix+std::to_string(axes[i].lo-1),"ERR RANGE");mask(0);
  ping();cmd(prefix+std::to_string(axes[i].hi+1),"ERR RANGE");mask(0);
  ping();cmd(prefix+std::to_string(axes[i].home+1),"ERR FIRST_HOME");mask(0);
  ping();arm(i,axes[i].home);mask(0);go(i,axes[i].home);mask(1u<<i);
  check(motors[i].firstPulse==axes[i].home,"attach preload");
  fakeMillis+=301;loop();mask(1u<<i); // unlike V1, keep holding
  ping();fakeMillis+=2000;loop();mask(1u<<i);
  ping();arm(i,axes[i].home+25);go(i,axes[i].home+25);mask(1u<<i);
  cmd(prefix+std::to_string(axes[i].home-1),"ERR STEP_LIMIT");mask(0);
 }
 ping();arm(1,1191);go(1,1191);mask(2);
 cmd("ARM 2 983","ERR HOLD_LIMIT");mask(0);check(cap==1,"cap");
 ping();cmd("LIMIT 6","OK LIMIT 6");unsigned m=0;
 for(unsigned i=0;i<N;++i){
  ping();arm(i,axes[i].home);mask(m);go(i,axes[i].home);m|=1u<<i;mask(m);
 }
 cmd("STATUS","OK STATUS HOLDING LAST 625 1191 983 1129 1045 896 MASK 63 LIMIT 6");
 auto before=attachCount;ping();arm(2,1008);go(2,1008);mask(63);
 check(attachCount==before,"reattach while holding");check(motors[1].pulse==1191,"other changed");
 cmd("RELEASE 2","OK RELEASE 2");mask(59);check(targets[2]==0,"stale target");
 cmd("ARM 2 1008","ERR FIRST_HOME");mask(0);
 ping();cmd("LIMIT 2","OK LIMIT 2");arm(1,1191);go(1,1191);arm(2,983);go(2,983);mask(6);
 ping();arm(2,1008);fakeMillis+=2000;loop();mask(6);check(!armed,"arm timeout");
 ping();fakeMillis+=3999;loop();mask(6);++fakeMillis;loop();mask(0);check(cap==1,"lease cap");
 ping();arm(3,1129);go(3,1129);cmd("LIMIT 6","ERR LIMIT_LOCKED");mask(0);
 ping();arm(5,896);go(5,896);cmd(std::string(50,'x'),"ERR BAD_LINE");mask(0);
 fakeMillis=UINT32_MAX-100;ping();arm(1,1191);go(1,1191);fakeMillis+=3999;loop();mask(2);++fakeMillis;loop();mask(0);
 ping();arm(0,625);go(0,625);stop();cmd("STATUS","OK STATUS IDLE LAST 0 0 0 0 0 0 MASK 0 LIMIT 1");
 check(attachCount==detachCount,"unbalanced attach");
 std::cout<<"PASS "<<checks<<" hold firmware assertions; mocked GPIO/Servo only\n";
}
