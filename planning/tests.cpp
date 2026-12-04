#include "model.hpp"
#include "solver.hpp"
#include <cmath>
#include <iostream>
#include <stdexcept>

using namespace algoos::planning;
void check(bool passed,const char* message) {
  if (!passed) throw std::runtime_error(message);
}

int main() try {
  Input input;
  input.machines={{"eval-01","eval",1,1,100,0,1024,100,{}},
                  {"eval-02","eval",1,2,100,0,1024,100,{}},
                  {"compile-01","compile",1,1,100,0,1024,0,{}}};
  input.tasks={{"compile","P","","compile","",10,128,0,{},{}},
               {"test-1","P","001","eval","",100,128,0,{{"input",100}},{"compile"}},
               {"test-2","P","002","eval","",100,128,0,{{"input",100}},{"test-1"}}};
  validate_and_order(input);
  auto greedy=solve(input,false,7,0);
  auto result=simulate(input,greedy,false);
  check(input.machines[greedy[0]].role=="compile","compile role compatibility");
  check(result.tasks[1].start_ms>=result.tasks[0].finish_ms,"compile dependency");
  check(result.tasks[2].start_ms>=result.tasks[1].finish_ms,"eval dependency");
  check(result.download_bytes==100,"cache reuse");
  auto annealed=solve(input,true,7,100);
  check(simulate(input,annealed,false).makespan_ms<=result.makespan_ms,"annealing best solution");
  check(annealed==solve(input,true,7,100),"fixed seed reproducibility");
  input.tasks[0].dependencies={"test-2"};
  bool cycle=false;
  try { validate_and_order(input); } catch (const std::exception&) { cycle=true; }
  check(cycle,"cyclic graph rejected");
  input.tasks[0].dependencies.clear();
  input.tasks[0].memory_bytes=2048;
  bool memory=false;
  try { validate_and_order(input); } catch (const std::exception&) { memory=true; }
  check(memory,"infeasible memory rejected");
  input.tasks[0].memory_bytes=128;
  input.machines[2].role="auto";
  input.machines[2].allowed_roles={"eval","compile"};
  choose_pool_roles(input);
  check(input.machines[2].role=="compile","pool allocation retains compile capacity");
  std::cout<<"planner dependencies, cache, roles, memory and seed passed\n";
  return 0;
} catch (const std::exception& e) { std::cerr<<e.what()<<'\n'; return 1; }
