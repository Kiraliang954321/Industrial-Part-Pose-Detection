#include "../nano_arm_control_v3.ino"
#include <iostream>
#include <stdexcept>
static unsigned checks=0;
static void check(bool b,const char* m){if(!b)throw std::runtime_error(m);++checks;}
static std::string send(const std::string& s){
 Serial.output.clear();for(unsigned char b:s+"\n")Serial.input.push_back(b);loop();return Serial.output;
}
static void cmd(const std::string& s,const std::string& exp){
 auto r=send(s);if(r!=exp+"\n")throw std::runtime_error(s+" -> "+r+" expected "+exp);++checks;
}
static void masks(unsigned m){check(mask==m,"mask");for(unsigned i=0;i<N;++i)check(motors[i].attached()==bool(m&(1u<<i)),"attach state");}
static void ping(){cmd("PING","OK PING");}
static void advance(uint32_t n){fakeMillis+=n;loop();}
static void armGo(unsigned i,unsigned v){cmd("ARM "+std::to_string(i)+" "+std::to_string(v),"OK ARM");cmd("GO","OK GO");}
static void reset(){cmd("STOP","OK STOP");masks(0);check(cap==1&&speed==2&&!lease&&!armed&&moving==-1,"reset");for(unsigned i=0;i<N;++i)check(!pos[i]&&!goal[i]&&lo[i]==axes[i].startLo&&hi[i]==axes[i].startHi&&ref[i]==axes[i].ref,"reset axis");}
int main(){
 setup();check(Serial.output=="READY NANO_ARM_CONTROL V3 IDLE\n","startup");masks(0);check(!attachCount,"startup attached");
 cmd("INFO","OK NANO_ARM_CONTROL V3");cmd("ARM 0 625","ERR NO_LEASE");
 ping();cmd("GO","ERR NOT_ARMED");reset();
 for(unsigned i=0;i<N;++i){
  ping();cmd("ARM "+std::to_string(i)+" "+std::to_string(axes[i].ref+1),"ERR FIRST_REF_OR_CAP");masks(0);
  ping();armGo(i,axes[i].ref);masks(1u<<i);check(motors[i].firstPulse==axes[i].ref,"preload");
  ping();advance(301);masks(1u<<i);
  unsigned end=axes[i].startHi;
  armGo(i,end);check(pos[i]==axes[i].ref&&goal[i]==end&&moving==int(i),"no target jump");
  advance(19);check(pos[i]==axes[i].ref,"early ramp");
  advance(1);check(pos[i]==axes[i].ref+2,"ramp 2");
  advance(200);check(pos[i]==axes[i].ref+4,"no catchup");
  cmd("HALT","OK HALT");check(goal[i]==pos[i]&&moving<0,"halt hold");masks(1u<<i);
  armGo(i,end);while(moving>=0){ping();auto prev=pos[i];advance(20);check(pos[i]>=prev&&pos[i]<=prev+2&&pos[i]<=end,"ascending ramp");}
  check(pos[i]==end,"goal reached");
  cmd("WIDEN "+std::to_string(i)+" 1","OK WIDEN");
  check(hi[i]==end+25&&pos[i]==end,"widen not motion");
  armGo(i,end+25);advance(20);check(pos[i]==end+2,"widened ramp");
  cmd("HALT","OK HALT");cmd("RELEASE "+std::to_string(i),"OK RELEASE");masks(0);
  reset();
 }
 ping();cmd("RANGE 0 510 1200 625","ERR RANGE");masks(0);
 ping();cmd("RANGE 0 544 1200 800","OK RANGE");check(ref[0]==800,"configured ref");
 cmd("LIMIT 6","OK LIMIT");cmd("SPEED 5","OK SPEED");
 armGo(0,800);check(motors[0].firstPulse==800,"custom preload");
 for(unsigned i=1;i<N;++i){armGo(i,axes[i].ref);} masks(63);
 armGo(0,1200);for(unsigned j=0;j<80;++j){ping();advance(20);}
 check(pos[0]==1200&&moving<0,"full range speed");for(unsigned i=1;i<N;++i)check(pos[i]==axes[i].ref&&motors[i].pulse==axes[i].ref,"other axes unchanged");
 armGo(0,544);advance(20);check(pos[0]==1195,"descending");
 cmd("HALT","OK HALT");masks(63);
 cmd("WIDEN 0 1","ERR EDGE");masks(0);
 ping();armGo(1,1191);cmd("ARM 2 983","ERR FIRST_REF_OR_CAP");masks(0);
 ping();armGo(1,1191);armGo(1,1316);cmd("ARM 1 1200","ERR BUSY_OR_AXIS");masks(0);
 ping();armGo(1,1191);cmd("RANGE 1 650 1400 1000","ERR RANGE_LOCKED");masks(0);
 ping();cmd("ARM 1 1191","OK ARM");advance(2000);cmd("GO","ERR NOT_ARMED");masks(0);
 ping();armGo(2,983);armGo(2,1108);advance(3999);masks(4);advance(1);masks(0);check(lo[0]==550&&cap==1,"lease reset");
 ping();armGo(3,1129);cmd(std::string(60,'a'),"ERR BAD_LINE");masks(0);
 ping();cmd("ARM 0 99999","ERR COMMAND");masks(0);
 fakeMillis=UINT32_MAX-10;ping();armGo(5,896);armGo(5,1044);advance(20);check(pos[5]==898,"wrap ramp");advance(3980);masks(0);
 reset();check(attachCount==detachCount,"balanced");
 std::cout<<"PASS "<<checks<<" V3 firmware assertions (mock Servo/GPIO)\n";
}
