// PC-only protocol simulator, compiled from the same .ino with mock peripherals.
#include "../nano_arm_control_v3.ino"
#include <iostream>
#include <cstdlib>
int main(){
 setup();
 std::cout<<Serial.output<<std::flush;
 std::string s;
 while(std::getline(std::cin,s)){
  if(!s.empty()&&s.back()=='\r')s.pop_back();
  Serial.output.clear();
  if(s.rfind("SIM_TICK ",0)==0){
   unsigned long n=std::strtoul(s.c_str()+9,nullptr,10);
   // Advance in discrete 20ms ticks, including heartbeat expiration.
   if(n>10000){std::cout<<"ERR SIM_TICK\n"<<std::flush;continue;}
   while(n>=20){fakeMillis+=20;loop();n-=20;}
   fakeMillis+=uint32_t(n);loop();std::cout<<"OK SIM_TICK\n"<<std::flush;continue;
  }
  for(unsigned char b:s+"\n")Serial.input.push_back(b);
  loop();std::cout<<Serial.output<<std::flush;
 }
}
